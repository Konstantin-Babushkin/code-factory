// The live `docker` scene (L61 task 2): the product runtime port against the host's real Docker daemon, with a throwaway
// one-service Compose stack under CF_LIVE_ROOT. `make contract.live SCENES=docker` is the only thing that proves the Docker
// lifecycle; `make verify` replays recorded outputs (t3/tests/contract/runtime.contract.ts) and cannot.
// The planted secret is made known to the adapter through an overlay of /run/project.env on the host port: the real file of
// the instance is not ours to write. So the scene proves that the adapter redacts what its secret sources hold, not that the
// instance's own project.env is read (the contract covers that on the fake host).
// Everything the scene makes is removed in a `finally`: its stack, the non-cf stack it started directly, and both directories.
import assert from "node:assert/strict";

import * as policy from "../../workflows/lib/policy.ts";
import type { HostPort, HostResult } from "../../workflows/lib/ports/host.ts";
import { createRuntime, PROJECT_ENV_FILE, type ComposeSetup, type DockerRunner, type ProductRuntimePort } from "../../workflows/lib/ports/runtime.ts";

export type DockerSceneDeps = {
  readonly host: HostPort;
  readonly runner: DockerRunner;
  readonly fetchText: (url: string) => Promise<string>;
  readonly now: () => number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly log: (line: string) => void;
};

const START_MINUTES = 5;
const DOCKER_TIMEOUT_MS = 5 * 60_000;
const HTTP_ATTEMPTS = 15;
const HTTP_PAUSE_MS = 1000;

const portFor = (deps: DockerSceneDeps, host: HostPort): ProductRuntimePort =>
  createRuntime({ policy, host, runner: deps.runner, log: deps.log });

// The host with one more line in /run/project.env, which is what makes the planted value a known secret.
const withKnownSecret = (host: HostPort, secret: string): HostPort => {
  const own = (): string => {
    const read = host.pathExists(PROJECT_ENV_FILE) ? host.readText(PROJECT_ENV_FILE) : null;
    return `${read?.ok === true ? read.value : ""}\nCF_CONTRACT_PLANTED=${secret}\n`;
  };
  return {
    freeDiskGb: (path) => host.freeDiskGb(path),
    repoConfigs: (dir) => host.repoConfigs(dir),
    configJson: (configDir, name) => host.configJson(configDir, name),
    prompts: (dir) => host.prompts(dir),
    readText: (path): HostResult<string> => (path === PROJECT_ENV_FILE ? { ok: true, value: own() } : host.readText(path)),
    listFiles: (dir, suffix) => host.listFiles(dir, suffix),
    env: (name) => host.env(name),
    tempDir: () => host.tempDir(),
    pathExists: (path) => path === PROJECT_ENV_FILE || host.pathExists(path),
    writeFile: (path, text) => host.writeFile(path, text),
    linkDir: (target, link) => host.linkDir(target, link),
    removeTree: (path) => host.removeTree(path),
  };
};

// null: this host can run the scene. Otherwise what is missing, as the runner prints it after `skipped:`.
export const dockerSkipReason = async (deps: DockerSceneDeps): Promise<string | null> => {
  const probe = await portFor(deps, deps.host).listOwned();
  if (probe.kind === "unavailable") return `missing ${probe.missing}`;
  const root = deps.host.env("CF_LIVE_ROOT");
  if (root === null || root === "") return "CF_LIVE_ROOT is not set";
  return deps.host.pathExists(root) ? null : `CF_LIVE_ROOT ${root} does not exist`;
};

const COMPOSE = `services:
  contractweb:
    image: busybox:1.37
    expose: ["8080"]
    environment:
      - PLANTED=\${PLANTED}
    command: ["sh", "-c", "echo planted $$PLANTED; exec httpd -f -p 8080 -h /site"]
    volumes:
      - ./site:/site:ro
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://127.0.0.1:8080/index.html"]
      interval: 2s
      timeout: 3s
      retries: 20
`;
const FOREIGN_COMPOSE = `services:
  keeper:
    image: busybox:1.37
    command: ["sleep", "3600"]
`;

const need = (what: string, step: { readonly ok: boolean; readonly reason?: string }): void => {
  if (!step.ok) throw new Error(`${what}: ${step.reason ?? "failed"}`);
};

export const runDockerRoundTrip = async (deps: DockerSceneDeps): Promise<void> => {
  const { host, runner, log } = deps;
  const liveRoot = host.env("CF_LIVE_ROOT");
  const instance = host.env("CF_INSTANCE");
  assert.ok(liveRoot !== null && liveRoot !== "" && instance !== null, "CF_LIVE_ROOT and CF_INSTANCE are needed");
  const stamp = String(deps.now());
  const secret = `planted-secret-${stamp}`;
  const marker = `contract-marker-${stamp}`;
  const dir = `${liveRoot}/contract-docker-${stamp}`;
  const foreignDir = `${liveRoot}/contract-docker-foreign-${stamp}`;
  // not cf-owned: no `cf-` prefix
  const foreign = `contractforeign${stamp}`;
  const runId = `contract-docker-${stamp}`;
  const project = policy.runtimeProjectName(instance, "pre", runId);
  assert.ok(project !== null, "no project name for the run");
  const port = portFor(deps, withKnownSecret(host, secret));
  const setup: ComposeSetup = { projectDir: dir, composeFiles: ["compose.yaml"], profile: null, envFile: `${dir}/.env.cf` };

  const cleanUp = async (): Promise<ReadonlyArray<string>> => {
    const problems: string[] = [];
    const stopped = await port.stop(project);
    if (stopped.kind !== "stopped") problems.push(`stop ${project}: ${JSON.stringify(stopped)}`);
    const down = await runner(["compose", "-p", foreign, "down", "--volumes", "--remove-orphans"], { timeoutMs: DOCKER_TIMEOUT_MS });
    if (down.exitCode !== 0) problems.push(`down ${foreign}: ${down.stderr.trim()}`);
    for (const path of [dir, foreignDir]) {
      const removed = host.removeTree(path);
      if (!removed.ok) problems.push(removed.reason);
    }
    return problems;
  };

  let failure: unknown = null;
  try {
    need("write the stack", host.writeFile(`${dir}/compose.yaml`, COMPOSE));
    need("write the stack", host.writeFile(`${dir}/site/index.html`, `${marker}\n`));
    need("write the stack", host.writeFile(`${dir}/.env.cf`, `PLANTED=${secret}\n`));
    need("write the foreign stack", host.writeFile(`${foreignDir}/compose.yaml`, FOREIGN_COMPOSE));

    const described = await port.describe(setup);
    assert.equal(described.kind, "described", JSON.stringify(described));
    assert.deepEqual(policy.isolationConflicts(described.model, dir), [], "the scene's own stack must show no isolation conflict");

    const started = await port.start({ runId, phase: "pre", setup, timeoutMinutes: START_MINUTES });
    assert.equal(started.kind, "started", JSON.stringify(started));
    assert.equal(started.project, project);
    const web = started.services[0];
    assert.ok(web !== undefined && web.containerPorts[0] !== undefined, `no service port in ${JSON.stringify(started.services)}`);
    log(`docker: started ${project}, service ${web.dnsName}:${web.containerPorts[0]} on ${started.networks.join(", ")}`);

    assert.deepEqual(await port.connect(project), { kind: "connected" });
    assert.deepEqual(await port.connect(project), { kind: "connected" }, "connecting twice must be success");
    const url = `http://${web.dnsName}:${web.containerPorts[0]}/index.html`;
    let body = "";
    for (let attempt = 1; attempt <= HTTP_ATTEMPTS && !body.includes(marker); attempt++) {
      body = await deps.fetchText(url).catch(() => "");
      if (!body.includes(marker)) await deps.sleep(HTTP_PAUSE_MS);
    }
    assert.ok(body.includes(marker), `${url} did not return the bind-mounted file (${marker}); got ${JSON.stringify(body.slice(0, 200))}`);

    const logs = await port.logs(project, { tailLines: 100 });
    assert.equal(logs.kind, "logs", JSON.stringify(logs));
    assert.ok(logs.text.includes(policy.REDACTED), `the logs show no ${policy.REDACTED}: ${logs.text.slice(-300)}`);
    assert.ok(!logs.text.includes(secret), "the planted secret is in the logs");

    const listed = await port.listOwned();
    assert.equal(listed.kind, "listed", JSON.stringify(listed));
    assert.ok(listed.projects.includes(project), `${project} is not in ${JSON.stringify(listed.projects)}`);

    const keeper = await runner(["compose", "-p", foreign, "-f", "compose.yaml", "--project-directory", foreignDir, "up", "-d"], { cwd: foreignDir, timeoutMs: DOCKER_TIMEOUT_MS });
    assert.equal(keeper.exitCode, 0, `the non-cf stack did not start: ${keeper.stderr.trim()}`);
    const refused = await port.stop(foreign);
    assert.equal(refused.kind, "refused", `stop of a project that is not cf-owned must be refused: ${JSON.stringify(refused)}`);
    const still = await runner(["compose", "ls", "--all", "--format", "json"], { timeoutMs: DOCKER_TIMEOUT_MS });
    assert.ok(still.stdout.includes(`"${foreign}"`), `the non-cf stack ${foreign} is gone after a refused stop`);
    const afterForeign = await port.listOwned();
    assert.equal(afterForeign.kind, "listed", JSON.stringify(afterForeign));
    assert.ok(!afterForeign.projects.includes(foreign), `${foreign} must not be listed as owned`);

    assert.deepEqual(await port.stop(project), { kind: "stopped" });
    const after = await port.listOwned();
    assert.equal(after.kind, "listed", JSON.stringify(after));
    assert.ok(!after.projects.includes(project), `${project} is still listed after stop`);
  } catch (error) {
    failure = error;
  }
  const problems = await cleanUp();
  for (const problem of problems) log(`docker: cleanup: ${problem}`);
  if (failure !== null) throw failure;
  if (problems.length > 0) throw new Error(`the scene passed but could not clean up: ${problems.join("; ")}`);
};
