// The scenes of `make contract.live` (cf-ports task 10, docs/design/cf-ports.md section 4 level 2): one per port, each
// asking the live system what the port's contract promises. The recorded-fixture and fake suites (t3/tests/contract/)
// need a scene a test builds (a PR in CONFLICTING state, a refused merge); here only what the live system shows by
// itself can be checked, so these are the subset of each contract that is checkable live, plus the git contract itself.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomBytes } from "node:crypto";
import { tmpdir } from "node:os";

import { parseUsageLine, taskDirId } from "../../workflows/lib/budget.ts";
import * as policy from "../../workflows/lib/policy.ts";
import { alertSettings } from "../../workflows/lib/watch.ts";
import { createGitPort } from "../../workflows/lib/ports/git.ts";
import { createGitHub, execGh, type GhRunner, type GitHubPort } from "../../workflows/lib/ports/github.ts";
import type { HostPort } from "../../workflows/lib/ports/host.ts";
import { createNotify } from "../../workflows/lib/ports/notify.ts";
import { createShell } from "../../workflows/lib/ports/shell.ts";
import { execDocker, type DockerRunner } from "../../workflows/lib/ports/runtime.ts";
import { createT3Cli, type T3CliPort } from "../../workflows/lib/ports/t3cli.ts";
import { createT3Log, T3_LOG_DIR } from "../../workflows/lib/ports/t3log.ts";
import { CLAUDE_PROJECTS, createTranscripts } from "../../workflows/lib/ports/transcripts.ts";
import { createRepoOps } from "../../workflows/lib/repo-ops.ts";
import { bareEngine, Fx, NO_SCHEMAS } from "../fakes/engine.ts";
import { dockerSkipReason, runDockerRoundTrip, type DockerSceneDeps } from "./docker-scene.ts";
import { engineScene } from "./engine-scene.ts";
import { threadsScene } from "./threads-scene.ts";
import { roundTrip, type RevertByGit } from "./github-round-trip.ts";
import { createPrEffectsProbe, type PrEffectsProbe } from "./pr-effects-probe.ts";
import type { Scene } from "./runner.ts";
import { runSmokeProduct, SMOKE_REPO, smokeProductSkipReason, type SmokeProductSceneDeps } from "./smoke-product-scene.ts";
import { pickFreePort, spawnT3Server, startThrowawayServer } from "./throwaway-t3.ts";

const DAY_MS = 24 * 3600 * 1000;
const PROMPT_NAMES = ["discuss", "plan", "implement", "review", "acceptance", "rules"];

export type LiveEnv = {
  // The deployed `config/` (repos/, alerts.json).
  readonly configDir: string;
  // The t3/ directory of the tree under test.
  readonly t3Dir: string;
  readonly host: HostPort;
  readonly now: () => number;
  readonly log: (line: string) => void;
};

const need = <T>(what: string, value: { readonly ok: true; readonly value: T } | { readonly ok: false; readonly reason: string }): T => {
  if (!value.ok) throw new Error(`${what}: ${value.reason}`);
  return value.value;
};

export const hostScene = (env: LiveEnv): Scene => ({
  name: "host",
  skipReason: async () => (env.host.pathExists(env.configDir) ? null : `no config dir at ${env.configDir}`),
  run: async () => {
    const repos = need("repo configs", env.host.repoConfigs(`${env.configDir}/repos`));
    assert.ok(repos.length > 0, "no repo config in config/repos");
    for (const r of repos) assert.equal(typeof r.raw.project, "string", `${r.repo}.json has no project`);
    const alerts = alertSettings(need("alerts config", env.host.configJson(env.configDir, "alerts.json")));
    const free = need(`free disk of ${alerts.diskPath}`, env.host.freeDiskGb(alerts.diskPath));
    assert.ok(Number.isFinite(free) && free >= 0, `free disk ${free}`);
    const prompts = need("prompts", env.host.prompts(`${env.configDir}/../prompts`));
    for (const name of PROMPT_NAMES) assert.ok((prompts[name] ?? "") !== "", `prompt ${name} missing or empty`);
    assert.ok((env.host.env("PATH") ?? "") !== "", "PATH is not set");
  },
});

export const t3cliScene = (env: LiveEnv, t3cli: T3CliPort): Scene => ({
  name: "t3cli",
  skipReason: async () => {
    const listed = await t3cli.listRuns();
    return !listed.ok && listed.reason.startsWith("cannot run t3") ? `no t3 CLI on this host (${listed.reason})` : null;
  },
  run: async () => {
    const listed = await t3cli.listRuns();
    if (!listed.ok) throw new Error(`list runs: ${listed.reason}`);
    const runs = listed.runs;
    assert.ok(runs.length > 0, "the live server lists no run at all");
    for (const r of runs.slice(0, 3)) {
      const shown = await t3cli.showRun(r.runId);
      if (!shown.ok) throw new Error(`show run ${r.runId}: ${shown.reason}`);
      assert.equal(shown.run.runId, r.runId);
      assert.equal(shown.run.workflow, r.workflow);
    }
    const missing = await t3cli.showRun("no-such-run");
    assert.equal(missing.ok, false, "showing a run that does not exist must fail");
    const questions = await t3cli.openQuestions();
    if (!questions.ok) throw new Error(`open questions: ${questions.reason}`);
    env.log(`t3cli: ${runs.length} runs listed, newest ${runs[0]!.workflow}@${runs[0]!.version} (${runs[0]!.status})`);
  },
});

export const t3logScene = (env: LiveEnv, logDir: string = T3_LOG_DIR): Scene => ({
  name: "t3log",
  skipReason: async () => (env.host.listFiles(logDir, "").ok ? null : `no T3 log dir at ${logDir}`),
  run: async () => {
    const events = createT3Log({ dir: logDir }).events({ modifiedSinceMs: 0 });
    const registered = events.filter((e) => e.kind === "registered");
    // A merge that deploys nothing logs no new registration and the server log rotates the old one out: absence is no failure.
    if (registered.length === 0) {
      env.log("t3log: no registration in window");
      return;
    }
    const newest = registered.reduce((a, b) => (b.atMs >= a.atMs ? b : a));
    assert.ok(newest.workflows.length > 0 && newest.workflows.every((w) => /^[\w-]+@\d+$/.test(w)), `workflow names of the newest registration: ${JSON.stringify(newest.workflows)}`);
    env.log(`t3log: ${registered.length} registrations, newest lists ${newest.workflows.join(" ")}`);
  },
});

export const transcriptsScene = (env: LiveEnv, root: string = CLAUDE_PROJECTS): Scene => {
  const port = createTranscripts(taskDirId);
  const read = () => port.usageLines({ root, since: env.now() - 7 * DAY_MS, taskIds: [] });
  return {
    name: "transcripts",
    skipReason: async () => (read().length > 0 ? null : `no cf transcript modified in the last 7 days under ${root}`),
    run: async () => {
      const lines = read();
      const usages = lines.flatMap(({ line }) => parseUsageLine(line) ?? []);
      assert.ok(usages.length > 0, `none of the ${lines.length} transcript lines read is a usage line`);
      for (const u of usages.slice(0, 50)) {
        assert.ok(u.model !== "" && [u.input, u.output, u.read, u.write5m, u.write1h].every(Number.isFinite), `usage line: ${JSON.stringify(u)}`);
      }
      env.log(`transcripts: ${lines.length} lines read, ${usages.length} are usage lines`);
    },
  };
};

export const gitScene = (env: LiveEnv): Scene => ({
  name: "git",
  skipReason: async () => null,
  run: () =>
    new Promise<void>((resolve, reject) => {
      execFile(process.execPath, ["--test", `${env.t3Dir}/tests/git-real.test.ts`], { maxBuffer: 64 * 1024 * 1024, timeout: 5 * 60_000 }, (error, stdout, stderr) =>
        error ? reject(new Error(`git contract on temp repos failed: ${`${stderr}${stdout}`.trim().split("\n").slice(-12).join(" | ")}`)) : resolve());
    }),
});

export const notifyScene = (env: LiveEnv): Scene => {
  const settings = () => {
    const alerts = env.host.configJson(env.configDir, "alerts.json");
    return alerts.ok ? alertSettings(alerts.value) : null;
  };
  return {
    name: "notify",
    skipReason: async () => {
      const s = settings();
      if (s === null) return `no alerts config in ${env.configDir}`;
      if (s.telegramTokenFile === null || s.chatId === null) return "alerts.json has no telegramTokenFile and chatId";
      return env.host.readText(s.telegramTokenFile).ok ? null : `Telegram token file ${s.telegramTokenFile} is not readable here`;
    },
    // A failed send is not retried into a second message: only a refused or failed attempt throws.
    run: async () => {
      const s = settings();
      assert.ok(s !== null, "alerts config disappeared");
      const logs: string[] = [];
      const sent = await createNotify({ tokenFile: s.telegramTokenFile, chatId: s.chatId, log: (line) => logs.push(line) })
        .send(`[TEST] code-factory contract.live ${new Date(env.now()).toISOString()}`);
      assert.equal(sent.kind, "sent", `Telegram did not accept the message: ${JSON.stringify(sent)} ${logs.join(" | ")}`);
    },
  };
};

const stampOf = (now: number): string => new Date(now).toISOString().replace(/[-:.]/g, "").replace("Z", "");

const READY_TIMEOUT_MS = 90_000;
const PROBE_LOAD_TIMEOUT_MS = 60_000;
const PROBE_RUN_TIMEOUT_MS = 120_000;
// A wait of the PR probe may take the whole of its own timeout (45 s) before it settles.
const PR_PROBE_RUN_TIMEOUT_MS = 180_000;
const POLL_MS = 500;
const SERVER_GRACE_MS = 2_000;

const sleepMs = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

// The deps of a probe on a throwaway second T3 server (the same server arrangement for the `engine` and `github` scenes).
const probeServerDeps = (env: LiveEnv) => {
  const cliFor = (baseDir: string): T3CliPort => createT3Cli({ cwd: env.t3Dir, baseDir, log: () => {} });
  return {
    cliFor, t3cli: createT3Cli({ cwd: env.t3Dir, log: () => {} }), libDir: `${env.t3Dir}/workflows/lib`, now: env.now, sleep: sleepMs, pollMs: POLL_MS, log: env.log,
    startServer: () => startThrowawayServer({
      tmpRoot: tmpdir(), spawnServer: spawnT3Server, pickPort: pickFreePort, sleep: sleepMs, pollMs: POLL_MS, graceMs: SERVER_GRACE_MS, readyTimeoutMs: READY_TIMEOUT_MS, log: env.log,
      isReady: async (baseDir) => (await cliFor(baseDir).listRuns()).ok,
    }),
  };
};

// The T3 engine and `T3.pullRequests` exist only inside a workflow run: the flows that need them throw here.
const outsideRunGitHub = (gh: GhRunner): GitHubPort => {
  const unreachable = (): never => {
    throw new Error("T3.pullRequests is reachable only inside a workflow run");
  };
  return createGitHub({
    policy, gh, engine: bareEngine().engine, schemas: NO_SCHEMAS,
    effects: { act: () => new Fx(async () => unreachable()), waitForChecks: () => new Fx(async () => unreachable()) },
  });
};

const livePrEffectsProbe = (env: LiveEnv, project: string): PrEffectsProbe =>
  createPrEffectsProbe({ ...probeServerDeps(env), project, loadTimeoutMs: PROBE_LOAD_TIMEOUT_MS, runTimeoutMs: PR_PROBE_RUN_TIMEOUT_MS });

export const githubScene = (env: LiveEnv, gh: GhRunner = execGh, probeFor: (project: string) => PrEffectsProbe = (project) => livePrEffectsProbe(env, project)): Scene => {
  const smoke = () => {
    const repos = env.host.repoConfigs(`${env.configDir}/repos`);
    return repos.ok ? repos.value.find((r) => r.repo === SMOKE_REPO) : undefined;
  };
  let trip: ReturnType<typeof roundTrip> | null = null;
  let probe: PrEffectsProbe | null = null;
  const build = (pr: PrEffectsProbe, project: string): ReturnType<typeof roundTrip> => {
    const config = smoke();
    assert.ok(config !== undefined, `no ${SMOKE_REPO} repo config`);
    const baseRef = String(config.raw.baseRef ?? "main");
    const github = outsideRunGitHub(gh);
    const shell = createShell({ policy, serverPath: env.host.env("PATH") ?? undefined });
    const git = createGitPort({ log: env.log });
    const ops = createRepoOps({ policy, shell, git, github, host: env.host });
    const revert: RevertByGit = (a) => ops.git.revertByGit(a);
    return roundTrip({ gh, github, revert, pr, project, baseRef, stamp: () => stampOf(env.now()), log: env.log });
  };
  return {
    name: "github",
    skipReason: async () => {
      if (smoke() === undefined) return `no ${SMOKE_REPO} repo config in ${env.configDir}/repos`;
      const auth = await gh(["auth", "status"], env.t3Dir);
      if (auth.code !== 0) return "gh is not authenticated (no GitHub token)";
      probe = probeFor(String(smoke()!.raw.project));
      return probe.skipReason();
    },
    // The probe's server is stopped here after every attempt, also a lost one: only a failed attempt gets `cleanup`.
    run: async () => {
      const config = smoke();
      assert.ok(config !== undefined, `no ${SMOKE_REPO} repo config`);
      const project = String(config.raw.project);
      probe ??= probeFor(project);
      try {
        trip = build(probe, project);
        await trip.run();
      } finally {
        await probe.stop();
      }
    },
    cleanup: async () => {
      try {
        await trip?.cleanup();
      } finally {
        await probe?.stop();
      }
    },
  };
};

const httpText = async (url: string): Promise<string> => (await fetch(url, { signal: AbortSignal.timeout(5000) })).text();

// The product runtime port against the host's Docker daemon (L61). It starts a throwaway stack under CF_LIVE_ROOT and removes it.
export const dockerScene = (env: LiveEnv, runner: DockerRunner = execDocker, fetchText: (url: string) => Promise<string> = httpText): Scene => {
  const deps: DockerSceneDeps = {
    host: env.host, runner, fetchText, now: env.now, log: env.log, sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  };
  return { name: "docker", skipReason: () => dockerSkipReason(deps), run: () => runDockerRoundTrip(deps) };
};

// The smoke repo's own Compose product, checked out by git under CF_LIVE_ROOT and run through the runtime port (L61 task 5).
export const smokeProductScene = (env: LiveEnv, runner: DockerRunner = execDocker, fetchText: (url: string) => Promise<string> = httpText): Scene => {
  const git = createGitPort({ log: env.log });
  const shell = createShell({ policy, serverPath: env.host.env("PATH") ?? undefined });
  const deps: SmokeProductSceneDeps = {
    host: env.host, runner, fetchText, now: env.now, log: env.log, sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    configDir: env.configDir, git,
    baseOps: createRepoOps({ policy, shell, git, github: outsideRunGitHub(execGh), host: env.host, log: env.log }).git,
    uniqueSuffix: () => randomBytes(4).toString("hex"),
  };
  return { name: "smoke-product", skipReason: () => smokeProductSkipReason(deps), run: () => runSmokeProduct(deps) };
};

// The engine adapter inside a run of a throwaway second T3 server, never the live one (engine-scene.ts).
export const liveEngineScene = (env: LiveEnv): Scene =>
  engineScene({ ...probeServerDeps(env), loadTimeoutMs: PROBE_LOAD_TIMEOUT_MS, runTimeoutMs: PROBE_RUN_TIMEOUT_MS });

// The thread-ending port against a waiting thread of a throwaway second T3 server (threads-scene.ts).
export const liveThreadsScene = (env: LiveEnv): Scene =>
  threadsScene({
    ...probeServerDeps(env),
    hasProviderCredential: () => env.host.env("CLAUDE_CODE_OAUTH_TOKEN") !== null,
    isProcessAlive: (pid) => {
      try {
        process.kill(pid, 0);
        return true;
      } catch {
        return false;
      }
    },
  });

export const allScenes = (env: LiveEnv): ReadonlyArray<Scene> => [
  hostScene(env),
  t3cliScene(env, createT3Cli({ cwd: env.t3Dir, log: () => {} })),
  t3logScene(env),
  transcriptsScene(env),
  gitScene(env),
  notifyScene(env),
  githubScene(env),
  dockerScene(env),
  smokeProductScene(env),
  liveEngineScene(env),
  liveThreadsScene(env),
];
