// The live smoke-product scene's sequence, run over the recorded-output replay of Docker, the fake git and the fake host (the live
// run itself is `make contract.live SCENES=smoke-product` on a Docker host): a worktree of the smoke base, the setup judged as the
// pipeline judges it, a start in the post phase, an HTTP answer with the marker, a stop, and the removal of everything the scene
// made, also when a step fails. It skips with a reason where something it needs is missing.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import type { DockerRunner } from "../workflows/lib/ports/runtime.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { HOSTNAME } from "./contract/runtime.contract.ts";
import { dockerFixture, ReplayDocker, type ReplayConfig } from "./fakes/docker.ts";
import { FakeClock } from "./fakes/engine.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { FakeHost } from "./fakes/host.ts";
import { SMOKE_MARKER, runSmokeProduct, smokeProductSkipReason, type SmokeProductSceneDeps } from "./live/smoke-product-scene.ts";
import { allScenes } from "./live/scenes.ts";

const NOW = 1700000000000;
const LIVE_ROOT = "/home/factory/cf-live";
const CONFIG_DIR = "/config";
const SUFFIX = "a1b2c3d4";
const SMOKE_BLOCK = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };

const stackOf = (suffix: string): string => policy.runtimeProjectName("spike", "post", `contract-smoke-product-${NOW}-${suffix}`) ?? "";

type WorldOptions = {
  readonly smoke?: Record<string, unknown> | null;
  readonly docker?: Partial<ReplayConfig>;
};

const world = async (options: WorldOptions = {}) => {
  const git = new FakeGit();
  const remote = await git.createRemote({ "compose.yaml": "services: {}\n", "site/index.html": `${SMOKE_MARKER}\n` });
  const project = await git.clone(remote);
  const host = new FakeHost();
  host.setEnv("CF_INSTANCE", "spike");
  host.setEnv("CF_LIVE_ROOT", LIVE_ROOT);
  host.writeFile("/etc/hostname", `${HOSTNAME}\n`);
  host.writeFile(`${LIVE_ROOT}/.keep`, "");
  host.writeFile(`${project}/.git`, "");
  const smoke = options.smoke === undefined ? { project, baseRef: "main", acceptance: true } : options.smoke === null ? null : { project, acceptance: true, ...options.smoke };
  if (smoke !== null) host.writeFile(`${CONFIG_DIR}/repos/code-factory-smoke.json`, JSON.stringify(smoke));
  else host.writeFile(`${CONFIG_DIR}/repos/other.json`, "{}");
  const docker = new ReplayDocker({
    docker: "ready", up: "ok", foreign: [], hostname: HOSTNAME, setupFor: () => "web",
    serviceLines: [{ service: "web", text: "serving" }],
    ...options.docker,
  });
  const logs: string[] = [];
  const preparedDirs: string[] = [];
  const baseOps = createRepoOps({
    policy, shell: { runConfigured: async () => { throw new Error("the scene runs no shell command"); } }, git: git.port,
    github: new FakeGitHub(new FakeClock()), host, tempDir: "/work",
  }).git;
  const deps = (change: Partial<SmokeProductSceneDeps> & { readonly suffix?: string } = {}): SmokeProductSceneDeps => {
    const { suffix = SUFFIX, ...rest } = change;
    const stack = stackOf(suffix);
    return {
      host, runner: docker.run, now: () => NOW, sleep: async () => {}, log: (line) => logs.push(line),
      configDir: CONFIG_DIR, git: git.port, uniqueSuffix: () => suffix,
      baseOps: {
        prepareBase: async (a) => {
          const prepared = await baseOps.prepareBase(a);
          preparedDirs.push(prepared.dir);
          return prepared;
        },
        dropBase: (a) => baseOps.dropBase(a),
      },
      // the stack answers only once cf joined its network
      fetchText: async (url) => {
        if (!docker.isAttached(`${stack}_default`)) throw new Error(`cannot reach ${url}`);
        return `<h1>${SMOKE_MARKER}</h1>\n`;
      },
      ...rest,
    };
  };
  const leftovers = async (): Promise<{ readonly projects: ReadonlyArray<string>; readonly worktrees: ReadonlyArray<string> }> => ({
    projects: docker.projects(), worktrees: (await git.listWorktrees(project)).map((w) => w.path),
  });
  return { git, host, docker, logs, project, preparedDirs, deps, leftovers };
};

const failing = (docker: ReplayDocker, isFailing: (args: ReadonlyArray<string>) => boolean, stderr = "boom", times = Infinity): DockerRunner => {
  let left = times;
  return async (args, call) => {
    if (left > 0 && isFailing(args)) {
      left -= 1;
      return { exitCode: 1, stdout: "", stderr, isTimedOut: false, spawnError: null };
    }
    return docker.run(args, call);
  };
};

test("a passing scene starts the product in the post phase, reads the marker over its network, and leaves nothing behind", async () => {
  const w = await world();
  await runSmokeProduct(w.deps());
  assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
  const up = w.docker.calls.find((c) => c.includes("up"));
  assert.ok(up?.includes(stackOf(SUFFIX)), `no up of ${stackOf(SUFFIX)}: ${JSON.stringify(up)}`);
  assert.match(stackOf(SUFFIX), /^cf-spike-post-/);
  assert.equal(w.preparedDirs.length, 1);
  assert.ok(w.preparedDirs[0]?.startsWith(`${LIVE_ROOT}/cf-post-`), w.preparedDirs[0]);
  assert.ok(w.docker.calls.some((c) => c.includes("logs")), "the logs were not read");
});

test("the worktree is the tip of the fetched base, made by the repo-ops function of the post-merge check", async () => {
  const w = await world();
  let tip = "";
  const deps = w.deps({
    fetchText: async () => {
      tip = (await w.git.resolveRef(w.preparedDirs[0] ?? "", "HEAD")) ?? "";
      return SMOKE_MARKER;
    },
  });
  await runSmokeProduct(deps);
  assert.equal(tip, await w.git.resolveRef(w.project, "origin/main"));
  assert.notEqual(tip, "");
});

test("without a runtime block in the smoke config the scene starts compose.yaml, service web, with a 5 minute start", async () => {
  const w = await world();
  await runSmokeProduct(w.deps());
  const at = w.docker.calls.findIndex((c) => c.includes("up"));
  assert.deepEqual(w.docker.calls[at]?.slice(w.docker.calls[at]!.indexOf("-f"), w.docker.calls[at]!.indexOf("-f") + 2), ["-f", "compose.yaml"]);
  assert.equal(w.docker.options[at]?.timeoutMs, 5 * 60_000);
});

test("a runtime block that is switched off is not used either: the default block runs", async () => {
  const w = await world({ smoke: { runtime: { enabled: false, composeFiles: ["nope.yaml"], service: "nothing" } } });
  await runSmokeProduct(w.deps());
  const at = w.docker.calls.findIndex((c) => c.includes("up"));
  assert.ok(w.docker.calls[at]?.includes("compose.yaml"));
  assert.equal(w.docker.options[at]?.timeoutMs, 5 * 60_000);
});

test("a runtime block that is switched on is used as the smoke config gives it", async () => {
  const w = await world({ smoke: { runtime: { ...SMOKE_BLOCK, composeFiles: ["other.yaml"], startTimeoutMinutes: 7 } } });
  await runSmokeProduct(w.deps());
  const at = w.docker.calls.findIndex((c) => c.includes("up"));
  assert.ok(w.docker.calls[at]?.includes("other.yaml"));
  assert.equal(w.docker.options[at]?.timeoutMs, 7 * 60_000);
});

test("a runtime block with a problem fails the scene with the list, before anything is made", async () => {
  const w = await world({ smoke: { runtime: { enabled: true, composeFiles: [], service: "not a name" } } });
  await assert.rejects(runSmokeProduct(w.deps()), /runtime check is switched on but cannot be used: runtime\.composeFiles lists no Compose file; runtime\.service "not a name" is not a service name/);
  assert.deepEqual(w.docker.calls, []);
  assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
});

test("a model that breaks the block fails the scene: a service with no healthcheck, one that is not there", async () => {
  const noHealthcheck = await world({ smoke: { runtime: { ...SMOKE_BLOCK, service: "api" } }, docker: { setupFor: () => "plain" } });
  await assert.rejects(runSmokeProduct(noHealthcheck.deps()), /service "api" defines no healthcheck/);
  assert.deepEqual(await noHealthcheck.leftovers(), { projects: [], worktrees: [noHealthcheck.project] });
  const missing = await world({ smoke: { runtime: { ...SMOKE_BLOCK, service: "ghost" } } });
  await assert.rejects(runSmokeProduct(missing.deps()), /service "ghost" is not in the Compose model/);
});

test("a product with an isolation conflict fails the scene and is never started", async () => {
  const w = await world({ smoke: { runtime: { ...SMOKE_BLOCK, readiness: "running" } }, docker: { setupFor: () => "conflicts" } });
  await assert.rejects(runSmokeProduct(w.deps()), /isolation conflict/);
  assert.ok(!w.docker.calls.some((c) => c.includes("up")));
  assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
});

test("an answer without the marker fails the scene, naming the URL, and the stack and worktree are still removed", async () => {
  const w = await world();
  await assert.rejects(runSmokeProduct(w.deps({ fetchText: async () => "<h1>other</h1>" })), /http:\/\/web:\d+\/ did not return the bind-mounted file \(code-factory-smoke: live\)/);
  assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
});

type StepFailure = { readonly step: string; readonly change: (w: Awaited<ReturnType<typeof world>>) => Partial<SmokeProductSceneDeps>; readonly docker?: Partial<ReplayConfig>; readonly error: RegExp };
const isDown = (args: ReadonlyArray<string>): boolean => args.includes("down");
const STEP_FAILURES: ReadonlyArray<StepFailure> = [
  { step: "the worktree of the base", change: (w) => (w.git.addWorktreeAtFailure = "disk is full", {}), error: /worktree-failed: .*disk is full/ },
  { step: "describe", change: () => ({}), docker: { setupFor: () => "broken" }, error: /"kind":"failed"/ },
  { step: "start", change: () => ({}), docker: { up: "fails" }, error: /"kind":"failed"/ },
  { step: "connect", change: (w) => ({ runner: failing(w.docker, (a) => a[0] === "network" && a[1] === "connect") }), error: /"kind":"failed"/ },
  { step: "the HTTP check", change: () => ({ fetchText: async () => "nothing here" }), error: /did not return the bind-mounted file/ },
  { step: "logs", change: (w) => ({ runner: failing(w.docker, (a) => a.includes("logs")) }), error: /"kind":"failed"/ },
  { step: "stop", change: (w) => ({ runner: failing(w.docker, isDown, "busy", 1) }), error: /"kind":"failed"/ },
  {
    step: "listOwned",
    change: (w) => ({ runner: async (args, call) => (args[0] === "compose" && args.includes("ls")
      ? { exitCode: 0, stdout: `[${dockerFixture("compose-ls-item.json").trim().replace("{{name}}", stackOf(SUFFIX))}]\n`, stderr: "", isTimedOut: false, spawnError: null }
      : w.docker.run(args, call)) }),
    error: /is still listed after stop/,
  },
];
for (const failure of STEP_FAILURES) {
  test(`a failure in ${failure.step} still removes the stack, the worktree and its git registration, and reaches the caller`, async () => {
    const w = await world({ docker: failure.docker ?? {} });
    const change = failure.change(w);
    await assert.rejects(runSmokeProduct(w.deps(change)), failure.error);
    assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
  });
}

test("a scene whose cleanup cannot stop the stack fails, naming it", async () => {
  const w = await world();
  const stubborn = failing(w.docker, isDown, "resource busy");
  await assert.rejects(runSmokeProduct(w.deps({ runner: stubborn })), (error: Error) => {
    assert.match(error.message, /cleanup also failed: stack cf-spike-post-\S+ is left on the daemon/);
    return true;
  });
});

test("a scene that passed but cannot remove the worktree fails, naming the worktree and the project", async () => {
  const w = await world();
  const deps = w.deps();
  await assert.rejects(
    runSmokeProduct({ ...deps, baseOps: { ...deps.baseOps, dropBase: async () => "refused to remove: busy" } }),
    (error: Error) => {
      assert.match(error.message, /the scene passed but could not clean up: the worktree of contract-smoke-product-\d+-a1b2c3d4 under CF_LIVE_ROOT and its git registration in \S+ are left: refused to remove: busy/);
      return true;
    },
  );
});

test("two scenes at the same time use their own project names and their own worktree directories", async () => {
  const w = await world();
  await Promise.all([runSmokeProduct(w.deps({ suffix: "11111111" })), runSmokeProduct(w.deps({ suffix: "22222222" }))]);
  const ups = w.docker.calls.filter((c) => c.includes("up")).map((c) => c[c.indexOf("-p") + 1]);
  assert.deepEqual([...ups].sort(), [stackOf("11111111"), stackOf("22222222")].sort());
  assert.equal(new Set(w.preparedDirs).size, 2);
  assert.deepEqual(await w.leftovers(), { projects: [], worktrees: [w.project] });
});

test("the scene skips, saying what is missing: the docker binary, a daemon, CF_INSTANCE, CF_LIVE_ROOT, the smoke config, its directory", async () => {
  assert.match((await smokeProductSkipReason((await world({ docker: { docker: "missing" } })).deps())) ?? "", /^missing the docker binary/);
  assert.match((await smokeProductSkipReason((await world({ docker: { docker: "no-daemon" } })).deps())) ?? "", /^missing a docker daemon that answers/);
  const noInstance = await world();
  noInstance.host.setEnv("CF_INSTANCE", null);
  assert.match((await smokeProductSkipReason(noInstance.deps())) ?? "", /^missing CF_INSTANCE/);
  const noRoot = await world();
  noRoot.host.setEnv("CF_LIVE_ROOT", null);
  assert.equal(await smokeProductSkipReason(noRoot.deps()), "CF_LIVE_ROOT is not set");
  const absent = await world();
  absent.host.setEnv("CF_LIVE_ROOT", "/home/factory/nowhere");
  assert.equal(await smokeProductSkipReason(absent.deps()), "CF_LIVE_ROOT /home/factory/nowhere does not exist");
  const noConfig = await world({ smoke: null });
  assert.equal(await smokeProductSkipReason(noConfig.deps()), `no code-factory-smoke repo config in ${CONFIG_DIR}/repos`);
  const noRepos = await world();
  assert.match((await smokeProductSkipReason(noRepos.deps({ configDir: "/nowhere" }))) ?? "", /^no code-factory-smoke repo config \(cannot list \/nowhere\/repos/);
  const noProject = await world({ smoke: { project: "/home/factory/missing-smoke" } });
  assert.equal(await smokeProductSkipReason(noProject.deps()), "the code-factory-smoke project directory /home/factory/missing-smoke does not exist");
});

test("the scene runs where Docker, the config and the project are all there", async () => {
  assert.equal(await smokeProductSkipReason((await world()).deps()), null);
});

test("make contract.live runs the scene by default, after docker", async () => {
  const w = await world();
  const names = allScenes({ configDir: CONFIG_DIR, t3Dir: "/t3", host: w.host, now: () => NOW, log: () => {} }).map((s) => s.name);
  assert.ok(names.includes("smoke-product"), names.join(" "));
  assert.match(names[names.indexOf("smoke-product") - 1] ?? "", /^dock/);
});
