// The live docker scene's sequence, run over the recorded-output replay (the live run itself is `make contract.live SCENES=docker`
// on a Docker host): the scene starts a stack, reaches it, reads redacted logs, is refused a non-cf stop, stops its own stack, and
// removes everything it made even when a step fails. It skips with a reason where Docker or CF_LIVE_ROOT is missing.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { DockerRunner } from "../workflows/lib/ports/runtime.ts";
import { HOSTNAME } from "./contract/runtime.contract.ts";
import { ReplayDocker, type ReplayConfig } from "./fakes/docker.ts";
import { FakeHost } from "./fakes/host.ts";
import { dockerSkipReason, runDockerRoundTrip, type DockerSceneDeps } from "./live/docker-scene.ts";

const NOW = 1700000000000;
const LIVE_ROOT = "/home/factory/cf-live";
const MARKER = `contract-marker-${NOW}`;
const SECRET = `planted-secret-${NOW}`;

const world = (change: Partial<ReplayConfig> = {}) => {
  const host = new FakeHost();
  host.setEnv("CF_INSTANCE", "spike");
  host.setEnv("CF_LIVE_ROOT", LIVE_ROOT);
  host.writeFile("/etc/hostname", `${HOSTNAME}\n`);
  host.writeFile(`${LIVE_ROOT}/.keep`, "");
  const docker = new ReplayDocker({
    docker: "ready", up: "ok", foreign: [], hostname: HOSTNAME, setupFor: () => "web",
    serviceLines: [{ service: "web", text: `planted ${SECRET}` }, { service: "web", text: "serving" }],
    ...change,
  });
  const logs: string[] = [];
  const deps = (runner: DockerRunner = docker.run, fetchText?: DockerSceneDeps["fetchText"]): DockerSceneDeps => ({
    host, runner, now: () => NOW, sleep: async () => {}, log: (line) => logs.push(line),
    // the stack answers only once cf joined its network
    fetchText: fetchText ?? (async (url) => {
      if (!docker.isAttached(`cf-spike-pre-contractdocker${NOW}_default`)) throw new Error(`cannot reach ${url}`);
      return `${MARKER}\n`;
    }),
  });
  return { host, docker, logs, deps };
};

test("a passing scene leaves no project on the daemon and no directory under CF_LIVE_ROOT", async () => {
  const w = world();
  await runDockerRoundTrip(w.deps());
  assert.deepEqual(w.docker.projects(), []);
  assert.equal(w.host.pathExists(`${LIVE_ROOT}/contract-docker-${NOW}`), false);
  assert.equal(w.host.pathExists(`${LIVE_ROOT}/contract-docker-foreign-${NOW}`), false);
});

test("the stack is started with the env file for interpolation, and the non-cf stack is started by the scene itself", async () => {
  const w = world();
  await runDockerRoundTrip(w.deps());
  assert.ok(w.docker.calls.some((c) => c.includes("up") && c.includes("--env-file")), "no up with --env-file");
  assert.ok(w.docker.calls.some((c) => c.includes(`contractforeign${NOW}`) && c.includes("up")), "the non-cf stack was never started");
});

test("a step that fails still removes the stacks and the directories, and the error reaches the caller", async () => {
  const w = world();
  await assert.rejects(runDockerRoundTrip(w.deps(undefined, async () => "nothing here")), /did not return the bind-mounted file/);
  assert.deepEqual(w.docker.projects(), []);
  assert.equal(w.host.pathExists(`${LIVE_ROOT}/contract-docker-${NOW}`), false);
});

test("a stack that does not come up fails the scene and is still removed", async () => {
  const w = world({ up: "fails" });
  await assert.rejects(runDockerRoundTrip(w.deps()), /"kind":"failed"/);
  assert.deepEqual(w.docker.projects(), []);
});

test("a scene whose cleanup cannot remove the non-cf stack fails, naming it", async () => {
  const w = world();
  const stubborn: DockerRunner = async (args, call) => (args.includes("down") && args.includes(`contractforeign${NOW}`)
    ? { exitCode: 1, stdout: "", stderr: "resource busy", isTimedOut: false, spawnError: null }
    : w.docker.run(args, call));
  await assert.rejects(runDockerRoundTrip(w.deps(stubborn)), /could not clean up: down contractforeign\d+: resource busy/);
});

test("the planted secret never reaches the log lines the scene prints", async () => {
  const w = world();
  await runDockerRoundTrip(w.deps());
  assert.ok(w.logs.every((line) => !line.includes(SECRET)), w.logs.join("\n"));
});

test("the scene skips, saying what is missing: CF_INSTANCE, the docker binary, a daemon, CF_LIVE_ROOT, its directory", async () => {
  const noInstance = world();
  noInstance.host.setEnv("CF_INSTANCE", null);
  assert.match((await dockerSkipReason(noInstance.deps())) ?? "", /^missing CF_INSTANCE/);
  assert.match((await dockerSkipReason(world({ docker: "missing" }).deps())) ?? "", /^missing the docker binary/);
  assert.match((await dockerSkipReason(world({ docker: "no-daemon" }).deps())) ?? "", /^missing a docker daemon that answers/);
  const noRoot = world();
  noRoot.host.setEnv("CF_LIVE_ROOT", null);
  assert.equal(await dockerSkipReason(noRoot.deps()), "CF_LIVE_ROOT is not set");
  const absent = world();
  absent.host.setEnv("CF_LIVE_ROOT", "/home/factory/nowhere");
  assert.equal(await dockerSkipReason(absent.deps()), "CF_LIVE_ROOT /home/factory/nowhere does not exist");
});

test("the scene runs where Docker, a daemon and CF_LIVE_ROOT are all there", async () => {
  assert.equal(await dockerSkipReason(world().deps()), null);
});
