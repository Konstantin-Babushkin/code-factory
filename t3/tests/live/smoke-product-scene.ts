// The live `smoke-product` scene (L61 task 5): the whole product lifecycle on a real product checked out by git. A detached
// worktree of the smoke repo's base under CF_LIVE_ROOT (repo-ops' `prepareBase`, as the post-merge check makes it), the setup
// judged the way the pipeline judges it (`runtimeConfig`, `runtimeModelProblems`, `isolationConflicts`), the stack started
// through the runtime port, reached over its network, read, stopped and removed. `make contract.live SCENES=smoke-product` is the
// only thing that proves it; `make verify` runs the same sequence over the recorded-output replay.
// Everything the scene makes is removed in a `finally`: its stack and the worktree with its git registration.
// Two scenes at once (two merges) do not collide: the project name and the directory both come from this run's own id.
import assert from "node:assert/strict";

import type { GitOps } from "../../workflows/lib/pipeline.ts";
import * as policy from "../../workflows/lib/policy.ts";
import type { GitPort } from "../../workflows/lib/ports/git.ts";
import { createRuntime } from "../../workflows/lib/ports/runtime.ts";
import { dockerSkipReason, type DockerSceneDeps } from "./docker-scene.ts";

export const SMOKE_REPO = "code-factory-smoke";
export const SMOKE_MARKER = "code-factory-smoke: live";

export type SmokeProductSceneDeps = DockerSceneDeps & {
  // The deployed `config/` (repos/).
  readonly configDir: string;
  readonly git: Pick<GitPort, "fetchBase" | "resolveRef">;
  readonly baseOps: Pick<GitOps, "prepareBase" | "dropBase">;
  // Tells two runs of the scene apart when they start in the same millisecond.
  readonly uniqueSuffix: () => string;
};

const HTTP_ATTEMPTS = 15;
const HTTP_PAUSE_MS = 1000;
const LOG_TAIL_LINES = 100;

// What the scene starts when the smoke repo's config has no runtime block that is switched on.
const DEFAULT_RUNTIME_CONFIG = {
  acceptance: true,
  runtime: {
    enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck", envFile: null, profile: null, startTimeoutMinutes: 5,
  },
};

type SmokeConfig = { readonly project: string; readonly baseRef: string; readonly raw: Record<string, unknown> };

const smokeConfig = (deps: SmokeProductSceneDeps): SmokeConfig | string => {
  const repos = deps.host.repoConfigs(`${deps.configDir}/repos`);
  if (!repos.ok) return `no ${SMOKE_REPO} repo config (${repos.reason})`;
  const found = repos.value.find((r) => r.repo === SMOKE_REPO);
  if (found === undefined) return `no ${SMOKE_REPO} repo config in ${deps.configDir}/repos`;
  const project = found.raw.project;
  if (typeof project !== "string" || project === "") return `the ${SMOKE_REPO} repo config names no project directory`;
  return { project, baseRef: typeof found.raw.baseRef === "string" && found.raw.baseRef !== "" ? found.raw.baseRef : "main", raw: found.raw };
};

// null: this host can run the scene. Otherwise what is missing, as the runner prints it after `skipped:`.
export const smokeProductSkipReason = async (deps: SmokeProductSceneDeps): Promise<string | null> => {
  const docker = await dockerSkipReason(deps);
  if (docker !== null) return docker;
  const config = smokeConfig(deps);
  if (typeof config === "string") return config;
  return deps.host.pathExists(config.project) ? null : `the ${SMOKE_REPO} project directory ${config.project} does not exist`;
};

const settingsOf = (raw: Record<string, unknown>): policy.RuntimeSettings => {
  const own = policy.runtimeConfig(raw);
  const config = own.kind === "off" ? policy.runtimeConfig(DEFAULT_RUNTIME_CONFIG) : own;
  if (config.kind === "invalid") throw new Error(policy.runtimeProblemsReason(config.problems));
  assert.equal(config.kind, "on", "the default runtime block must be usable");
  return config.settings;
};

const cleanUp = async (a: { port: ReturnType<typeof createRuntime>; deps: SmokeProductSceneDeps; project: string; stack: string; runId: string; isStackLeft: boolean }): Promise<ReadonlyArray<string>> => {
  const problems: string[] = [];
  if (a.isStackLeft) {
    const stopped = await a.port.stop(a.stack);
    if (stopped.kind !== "stopped") problems.push(`stack ${a.stack} is left on the daemon: ${JSON.stringify(stopped)}`);
  }
  const dropped = await a.deps.baseOps.dropBase({ project: a.project, runId: a.runId });
  if (dropped !== "") problems.push(`the worktree of ${a.runId} under CF_LIVE_ROOT and its git registration in ${a.project} are left: ${dropped}`);
  return problems;
};

export const runSmokeProduct = async (deps: SmokeProductSceneDeps): Promise<void> => {
  const { log } = deps;
  const instance = deps.host.env("CF_INSTANCE");
  const config = smokeConfig(deps);
  assert.ok(instance !== null && typeof config !== "string", `CF_INSTANCE and the ${SMOKE_REPO} repo config are needed`);
  const settings = settingsOf(config.raw);
  const runId = `contract-smoke-product-${deps.now()}-${deps.uniqueSuffix()}`;
  const stack = policy.runtimeProjectName(instance, "post", runId);
  assert.ok(stack !== null, `no project name for the run ${runId}`);
  const port = createRuntime({ policy, host: deps.host, runner: deps.runner, log });
  const state = { isStackLeft: false };

  let failure: unknown = null;
  try {
    const fetched = await deps.git.fetchBase(config.project, config.baseRef);
    assert.ok(fetched.ok, `fetching origin/${config.baseRef} of ${config.project} failed: ${fetched.ok ? "" : fetched.reason}`);
    const tip = await deps.git.resolveRef(config.project, `origin/${config.baseRef}`);
    assert.ok(policy.isSha(tip), `origin/${config.baseRef} of ${config.project} does not resolve`);
    const base = await deps.baseOps.prepareBase({ project: config.project, baseRef: config.baseRef, runId, mergeCommit: tip });
    assert.equal(base.outcome, "ready", `no worktree of origin/${config.baseRef}: ${base.outcome}: ${base.detail}`);
    log(`smoke-product: ${config.project} origin/${config.baseRef} at ${base.tip} checked out in ${base.dir}`);
    const setup = policy.runtimeSetup(settings, base.dir);

    const described = await port.describe(setup);
    assert.equal(described.kind, "described", JSON.stringify(described));
    const problems = policy.runtimeModelProblems(settings, described.model);
    assert.deepEqual(problems, [], `the model breaks the runtime block: ${problems.join("; ")}`);
    assert.deepEqual(policy.isolationConflicts(described.model, base.dir), [], "the product must show no isolation conflict");

    state.isStackLeft = true;
    const started = await port.start({ runId, phase: "post", setup, timeoutMinutes: settings.startTimeoutMinutes });
    assert.equal(started.kind, "started", JSON.stringify(started));
    assert.equal(started.project, stack);
    const service = started.services.find((s) => s.name === settings.service);
    const containerPort = service?.containerPorts[0];
    assert.ok(service !== undefined && containerPort !== undefined, `no port of service ${settings.service} in ${JSON.stringify(started.services)}`);
    log(`smoke-product: started ${stack}, service ${service.dnsName}:${containerPort} on ${started.networks.join(", ")}`);

    const connected = await port.connect(stack);
    assert.equal(connected.kind, "connected", JSON.stringify(connected));
    const url = `http://${service.dnsName}:${containerPort}/`;
    let body = "";
    for (let attempt = 1; attempt <= HTTP_ATTEMPTS && !body.includes(SMOKE_MARKER); attempt++) {
      body = await deps.fetchText(url).catch(() => "");
      if (!body.includes(SMOKE_MARKER)) await deps.sleep(HTTP_PAUSE_MS);
    }
    assert.ok(body.includes(SMOKE_MARKER), `${url} did not return the bind-mounted file (${SMOKE_MARKER}); got ${JSON.stringify(body.slice(0, 200))}`);

    const logs = await port.logs(stack, { tailLines: LOG_TAIL_LINES });
    assert.equal(logs.kind, "logs", JSON.stringify(logs));

    const stopped = await port.stop(stack, { timeoutMinutes: settings.stopTimeoutMinutes });
    assert.equal(stopped.kind, "stopped", JSON.stringify(stopped));
    state.isStackLeft = false;
    const after = await port.listOwned();
    assert.equal(after.kind, "listed", JSON.stringify(after));
    assert.ok(!after.projects.includes(stack), `${stack} is still listed after stop`);
  } catch (error) {
    failure = error;
  }
  const problems = await cleanUp({ port, deps, project: config.project, stack, runId, isStackLeft: state.isStackLeft });
  for (const problem of problems) log(`smoke-product: cleanup: ${problem}`);
  if (failure !== null) {
    if (problems.length === 0) throw failure;
    throw new Error(`${failure instanceof Error ? failure.message : String(failure)}; cleanup also failed: ${problems.join("; ")}`);
  }
  if (problems.length > 0) throw new Error(`the scene passed but could not clean up: ${problems.join("; ")}`);
};
