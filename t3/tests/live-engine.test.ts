// The `engine` live scene (tests/live/engine-scene.ts) without a T3 server: what counts as a good probe run, what the scene
// does with a bad or a stuck one, and that the throwaway server and its directory are released in every case.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import type { RunResult, RunsResult, T3CliPort, T3Run, T3Step } from "../workflows/lib/ports/t3cli.ts";
import { runScenes } from "./live/runner.ts";
import { engineScene, isSettled, judgeProbe, PROBE_WORKFLOW } from "./live/engine-scene.ts";
import { startThrowawayServer, type ServerProcess, type ThrowawayServer, type ThrowawayServerDeps } from "./live/throwaway-t3.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);

type Shown = Extract<RunResult, { readonly ok: true }>;

const RUN: T3Run = {
  runId: "r1", workflow: PROBE_WORKFLOW, version: 1, title: "engine probe", status: "completed", detail: null,
  startedAt: "2026-11-27T16:00:00.000Z", endedAt: "2026-11-27T16:00:03.000Z",
};
const STEP_NAMES = ["sum", "store", "refuses", "nobody-signals", "signal", "runs"];
const steps = (names: ReadonlyArray<string> = STEP_NAMES): ReadonlyArray<T3Step> =>
  names.map((name) => ({ name, kind: name === "nobody-signals" ? "wait" : "step", status: "completed", attempts: 1 }));
const GOOD_RESULT = {
  sum: 42, store: { first: null, afterSet: 1, updated: 2, afterUpdate: 2 }, refused: { outcome: "failed", reason: "refused on purpose" },
  woken: false, signalled: 0, own: { listed: true, tags: ["engine-probe"] },
};
const shown = (over: Partial<Shown> = {}): Shown => ({ ok: true, run: RUN, steps: steps(), result: GOOD_RESULT, ...over });

describe("judgeProbe: what the real runtime must have done with the adapter", () => {
  const cases: ReadonlyArray<{ readonly name: string; readonly run: Shown; readonly problem: RegExp | null }> = [
    { name: "a completed run with every step and the expected result is good", run: shown(), problem: null },
    { name: "a run that paused on a step is a problem and names the status and what T3 said", run: shown({ run: { ...RUN, status: "paused", detail: "boom" }, steps: steps(["sum"]), result: null }), problem: /ended paused \(boom\)/ },
    { name: "a run that lacks a step is a problem", run: shown({ steps: steps(["sum", "store", "refuses"]) }), problem: /steps sum,store,refuses, expected/ },
    { name: "a step that did not complete is a problem", run: shown({ steps: steps().map((s) => (s.name === "signal" ? { ...s, status: "failed" } : s)) }), problem: /step signal is failed/ },
    { name: "a store entry that does not hold what was set is a problem", run: shown({ result: { ...GOOD_RESULT, store: { ...GOOD_RESULT.store, afterSet: null } } }), problem: /result\.store is/ },
    { name: "a wait that was woken although nobody signalled is a problem", run: shown({ result: { ...GOOD_RESULT, woken: true } }), problem: /result\.woken is true, expected false/ },
    { name: "a failed step.try without the reason is a problem", run: shown({ result: { ...GOOD_RESULT, refused: { outcome: "done" } } }), problem: /result\.refused/ },
    { name: "a run that cannot list itself is a problem", run: shown({ result: { ...GOOD_RESULT, own: { listed: false, tags: [] } } }), problem: /result\.own/ },
    { name: "a title that did not reach T3 is a problem", run: shown({ run: { ...RUN, title: "cf-engine-probe k" } }), problem: /run title is "cf-engine-probe k"/ },
    { name: "no result at all is a problem for every field", run: shown({ result: null }), problem: /result\.sum is undefined/ },
  ];
  for (const c of cases) {
    test(c.name, () => {
      const problems = judgeProbe(c.run);
      if (c.problem === null) assert.deepEqual(problems, []);
      else assert.ok(problems.some((p) => c.problem?.test(p)), problems.join(" | "));
    });
  }

  test("a run is settled once it is neither running nor waiting", () => {
    assert.deepEqual(["running", "waiting", "completed", "paused", "failed", "cancelled"].map(isSettled), [false, false, true, true, true, true]);
  });
});

type Released = { stopped: number };
const fakeServerDeps = (over: Partial<ThrowawayServerDeps> = {}, released: Released = { stopped: 0 }): { deps: ThrowawayServerDeps; released: Released; baseDirs: string[] } => {
  const baseDirs: string[] = [];
  const process: ServerProcess = { stop: async () => { released.stopped += 1; } };
  const deps: ThrowawayServerDeps = {
    tmpRoot: makeTempDir("cf-live-engine-"),
    spawnServer: (baseDir) => { baseDirs.push(baseDir); return process; },
    pickPort: async () => 4000,
    isReady: async () => true,
    sleep: async () => {},
    readyTimeoutMs: 1000, pollMs: 100, graceMs: 0, log: () => {},
    ...over,
  };
  return { deps, released, baseDirs };
};

describe("startThrowawayServer", () => {
  test("it makes a data directory with workflows enabled and a workflows folder, and stop removes the directory and stops the server", async () => {
    const { deps, released, baseDirs } = fakeServerDeps();
    const server = await startThrowawayServer(deps);
    assert.deepEqual(baseDirs, [server.baseDir]);
    assert.deepEqual(JSON.parse(readFileSync(join(server.baseDir, "userdata", "settings.json"), "utf8")), { workflowsEnabled: true });
    assert.equal(server.workflowsDir, join(server.baseDir, "workflows"));
    assert.ok(existsSync(server.workflowsDir));
    await server.stop();
    assert.equal(released.stopped, 1);
    assert.equal(existsSync(server.baseDir), false);
  });

  test("it waits, polling, until the server answers", async () => {
    let asked = 0;
    const sleeps: number[] = [];
    const { deps } = fakeServerDeps({ isReady: async () => ++asked === 3, sleep: async (ms) => { sleeps.push(ms); } });
    const server = await startThrowawayServer(deps);
    assert.deepEqual(sleeps, [100, 100]);
    await server.stop();
  });

  test("nothing asks the server during the grace period, then it is polled as usual", async () => {
    const events: string[] = [];
    const { deps } = fakeServerDeps({ graceMs: 2000, isReady: async () => { events.push("asked"); return true; }, sleep: async (ms) => { events.push(`sleep ${ms}`); } });
    const server = await startThrowawayServer(deps);
    assert.deepEqual(events, ["sleep 2000", "asked"]);
    await server.stop();
  });

  test("a server that never answers is stopped and its directory removed, and the error carries what the server printed", async () => {
    const baseDirs: string[] = [];
    const released: Released = { stopped: 0 };
    const { deps } = fakeServerDeps({
      isReady: async () => false,
      spawnServer: (baseDir) => { baseDirs.push(baseDir); writeFileSync(join(baseDir, "serve.log"), "Error: port in use"); return { stop: async () => { released.stopped += 1; } }; },
    });
    await assert.rejects(startThrowawayServer(deps), /did not answer within 1000 ms; its output ends: Error: port in use/);
    assert.equal(released.stopped, 1);
    assert.equal(baseDirs.length, 1);
    assert.equal(existsSync(baseDirs[0]!), false);
  });

  test("a server that cannot be started leaves no directory behind", async () => {
    const made: string[] = [];
    const { deps } = fakeServerDeps({ spawnServer: (baseDir) => { made.push(baseDir); throw new Error("no t3"); } });
    await assert.rejects(startThrowawayServer(deps), /no t3/);
    assert.equal(existsSync(made[0]!), false);
  });

  test("the directory is removed even when stopping the server fails", async () => {
    const { deps } = fakeServerDeps({ spawnServer: () => ({ stop: async () => { throw new Error("stuck"); } }) });
    const server = await startThrowawayServer(deps);
    await assert.rejects(server.stop(), /stuck/);
    assert.equal(existsSync(server.baseDir), false);
  });
});

type Sequence = ReadonlyArray<RunResult>;
const fakeCli = (starts: Sequence, shows: Sequence, calls: string[] = []): T3CliPort => {
  let started = 0;
  let showed = 0;
  const last = <T>(list: ReadonlyArray<T>, n: number): T => list[Math.min(n, list.length - 1)]!;
  return {
    listRuns: async (): Promise<RunsResult> => ({ ok: true, runs: [] }),
    openQuestions: async () => ({ ok: true, questions: [] }),
    showRun: async (id) => { calls.push(`show ${id}`); return last(shows, showed++); },
    startRun: async (workflow, key, input) => { calls.push(`start ${workflow} ${key} ${JSON.stringify(input)}`); return last(starts, started++); },
    addProject: async () => ({ ok: true }),
  };
};

const sceneFor = (cli: T3CliPort, over: { readonly runTimeoutMs?: number; readonly loadTimeoutMs?: number; readonly startFails?: string } = {}) => {
  const lib = makeTempDir("cf-live-engine-lib-");
  const stops: string[] = [];
  const workflows: string[] = [];
  let clock = 0;
  const started: string[] = [];
  const server = async (): Promise<ThrowawayServer> => {
    if (over.startFails !== undefined) throw new Error(over.startFails);
    const baseDir = makeTempDir("cf-live-engine-base-");
    const workflowsDir = join(baseDir, "workflows");
    mkdirSync(workflowsDir);
    workflows.push(workflowsDir);
    started.push(baseDir);
    return { baseDir, workflowsDir, stop: async () => { stops.push(baseDir); } };
  };
  const logs: string[] = [];
  const scene = engineScene({
    t3cli: cli, cliFor: () => cli, libDir: lib, now: () => clock, sleep: async (ms) => { clock += ms; }, pollMs: 100,
    loadTimeoutMs: over.loadTimeoutMs ?? 1000, runTimeoutMs: over.runTimeoutMs ?? 1000, log: (l) => logs.push(l),
    startServer: server,
  });
  return { scene, lib, stops, workflows, logs, started };
};

describe("the engine scene", () => {
  test("a good probe run passes: the probe file and the lib link are in the server's workflows folder, the run is keyed and carries a channel, and the server is stopped", async () => {
    const calls: string[] = [];
    const { scene, lib, stops, workflows, logs } = sceneFor(fakeCli([shown({ run: { ...RUN, status: "running" }, steps: [], result: null })], [shown({ run: { ...RUN, status: "waiting" } }), shown()], calls));
    await scene.run();
    assert.ok(existsSync(join(workflows[0]!, "engine-probe.ts")));
    assert.ok(existsSync(join(workflows[0]!, "lib")), "the lib link is made");
    assert.equal(realpathSync(join(workflows[0]!, "lib")), realpathSync(lib));
    assert.match(calls[0]!, new RegExp(`^start ${PROBE_WORKFLOW} engine-probe-\\d+ \\{"channel":"engine-probe-never-\\d+"\\}$`));
    assert.deepEqual(calls.slice(1), ["show r1", "show r1"]);
    assert.equal(stops.length, 1);
    assert.match(logs[0]!, /^engine: run r1 completed through 6 steps/);
  });

  test("a probe run that paused fails the scene with the problems and still stops the server", async () => {
    const { scene, stops } = sceneFor(fakeCli([shown({ run: { ...RUN, status: "paused", detail: "boom" }, steps: steps(["sum"]), result: null })], []));
    await assert.rejects(scene.run(), /the engine adapter on the real T3 runtime: run r1 ended paused \(boom\)/);
    assert.equal(stops.length, 1);
  });

  test("a run that never settles fails after the run timeout and stops the server", async () => {
    const waiting = shown({ run: { ...RUN, status: "waiting", detail: "nobody-signals" } });
    const { scene, stops } = sceneFor(fakeCli([waiting], [waiting]), { runTimeoutMs: 500 });
    await assert.rejects(scene.run(), /run r1 is still waiting \(nobody-signals\) after 500 ms/);
    assert.equal(stops.length, 1);
  });

  test("a server that does not know the probe yet is asked again until the load timeout, then the scene fails with its answer", async () => {
    const calls: string[] = [];
    const refusing: RunResult = { ok: false, reason: "exit 1: Unknown workflow cf-engine-probe" };
    const { scene, stops } = sceneFor(fakeCli([refusing, refusing, shown()], [shown()], calls));
    await scene.run();
    assert.equal(calls.filter((c) => c.startsWith("start")).length, 3);
    const stuck = sceneFor(fakeCli([refusing], []), { loadTimeoutMs: 300 });
    await assert.rejects(stuck.scene.run(), /the throwaway server never ran cf-engine-probe: exit 1: Unknown workflow/);
    assert.equal(stuck.stops.length, 1);
    assert.equal(stops.length, 1);
  });

  test("a run that cannot be shown fails the scene with the reason", async () => {
    const { scene, stops } = sceneFor(fakeCli([shown({ run: { ...RUN, status: "running" }, steps: [], result: null })], [{ ok: false, reason: "exit 1: gone" }]));
    await assert.rejects(scene.run(), /show run r1: exit 1: gone/);
    assert.equal(stops.length, 1);
  });

  test("cleanup after a failed attempt stops nothing twice", async () => {
    const { scene, stops } = sceneFor(fakeCli([shown({ run: { ...RUN, status: "paused" }, result: null })], []));
    await assert.rejects(scene.run());
    await scene.cleanup?.();
    assert.equal(stops.length, 1);
  });

  test("the scene is skipped when t3 cannot be run at all, without starting a server", async () => {
    const noT3 = { ...fakeCli([], []), listRuns: async (): Promise<RunsResult> => ({ ok: false, reason: "cannot run t3: spawn t3 ENOENT" }) };
    const made = sceneFor(noT3);
    assert.match((await made.scene.skipReason()) ?? "", /^no t3 CLI on this host \(cannot run t3/);
    assert.deepEqual(made.started, []);
  });

  test("the scene is skipped, with the reason, when the second server does not come up; a live server that lists no runs does not matter", async () => {
    const down = { ...fakeCli([], []), listRuns: async (): Promise<RunsResult> => ({ ok: false, reason: "exit 1: no server" }) };
    const made = sceneFor(down, { startFails: "the throwaway T3 server did not answer within 90000 ms" });
    assert.equal(await made.scene.skipReason(), "this host cannot run a second T3 server (the throwaway T3 server did not answer within 90000 ms)");
    assert.deepEqual(made.stops, []);
  });

  test("the runner prints the skip, does not run the scene and still exits 0", async () => {
    const down = { ...fakeCli([], []), listRuns: async (): Promise<RunsResult> => ({ ok: false, reason: "exit 1: no server" }) };
    const made = sceneFor(down, { startFails: "no port" });
    const lines: string[] = [];
    const out = await runScenes([made.scene], { maxAttempts: 3, backoffMs: 1, sleep: async () => {}, print: (l) => lines.push(l) });
    assert.equal(out.exitCode, 0);
    assert.deepEqual(lines, ["scene engine: skipped: this host cannot run a second T3 server (no port)", "contract.live: 0 passed, 1 skipped, 0 failed"]);
  });

  test("a host that can run the scene is not skipped, and run uses the server skipReason started instead of starting another", async () => {
    const made = sceneFor(fakeCli([shown()], []));
    assert.equal(await made.scene.skipReason(), null);
    assert.equal(made.started.length, 1);
    await made.scene.run();
    assert.equal(made.started.length, 1);
    assert.equal(made.stops.length, 1);
  });

  test("a second attempt after a failed one starts a server of its own", async () => {
    const made = sceneFor(fakeCli([shown({ run: { ...RUN, status: "paused" }, result: null })], []));
    assert.equal(await made.scene.skipReason(), null);
    await assert.rejects(made.scene.run());
    await assert.rejects(made.scene.run());
    assert.equal(made.started.length, 2);
    assert.equal(made.stops.length, 2);
  });

  test("cleanup stops a server that skipReason started and run never used", async () => {
    const made = sceneFor(fakeCli([], []));
    await made.scene.skipReason();
    await made.scene.cleanup?.();
    assert.equal(made.stops.length, 1);
  });
});
