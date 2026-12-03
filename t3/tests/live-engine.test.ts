// The `engine` live scene (tests/live/engine-scene.ts) without a T3 server: what counts as a good probe run, what the scene
// does with a bad or a stuck one, and that the throwaway server and its directory are released in every case.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import type { RunResult, RunsResult, SignalResult, T3CliPort, T3Run, T3Step } from "../workflows/lib/ports/t3cli.ts";
import { runScenes } from "./live/runner.ts";
import { engineScene, isSettled, judgeProbe, judgeRestartProbe, PROBE_WORKFLOW, RESTART_PROBE_WORKFLOW } from "./live/engine-scene.ts";
import { startThrowawayServer, type ServerProcess, type ThrowawayServer, type ThrowawayServerDeps } from "./live/throwaway-t3.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);

type Shown = Extract<RunResult, { readonly ok: true }>;

const RUN: T3Run = {
  runId: "r1", workflow: PROBE_WORKFLOW, version: 1, title: "engine probe", status: "completed", detail: null,
  startedAt: "2026-11-27T16:00:00.000Z", endedAt: "2026-11-27T16:00:03.000Z",
};
const STEP_NAMES = ["sum", "store", "refuses", "nobody-signals", "signal", "runs", "saying", "saying-effect"];
const steps = (names: ReadonlyArray<string> = STEP_NAMES): ReadonlyArray<T3Step> =>
  names.map((name) => ({ name, kind: name === "nobody-signals" ? "wait" : "step", status: "completed", attempts: 1, threadId: null }));
const GOOD_RESULT = {
  sum: 42, store: { first: null, afterSet: 1, updated: 2, afterUpdate: 2 }, refused: { outcome: "failed", reason: "refused on purpose" },
  woken: false, signalled: 0, own: { listed: true, tags: ["engine-probe"] }, saying: 7, sayingEffect: 8,
};
const shown = (over: Partial<Shown> = {}): Shown => ({ ok: true, run: RUN, steps: steps(), result: GOOD_RESULT, ...over });

const RESTART_RUN: T3Run = { ...RUN, runId: "r2", workflow: RESTART_PROBE_WORKFLOW, title: "cf-engine-restart-probe k" };
const RESTART_STEP_NAMES = ["first", "tried", "written", "hold", "after"];
const restartSteps = (names: ReadonlyArray<string> = RESTART_STEP_NAMES): ReadonlyArray<T3Step> =>
  names.map((name) => ({ name, kind: name === "hold" ? "wait" : "step", status: "completed", attempts: 1, threadId: null }));
const GOOD_RESTART_RESULT = { first: 1, tried: { outcome: "done", value: 1 }, written: 11, woken: true, executed: { first: 1, tried: 1, written: 1, value: 11 } };
const restartShown = (over: Partial<Shown> = {}): Shown => ({ ok: true, run: RESTART_RUN, steps: restartSteps(), result: GOOD_RESTART_RESULT, ...over });
// The two runs of a good scene, as the CLI answers them in order: the probe run is polled twice, the restart run once until it waits and once after the signal.
const GOOD_STARTS: Sequence = [shown({ run: { ...RUN, status: "running" }, steps: [], result: null }), restartShown({ run: { ...RESTART_RUN, status: "running" }, steps: [], result: null })];
const GOOD_SHOWS: Sequence = [shown({ run: { ...RUN, status: "waiting" } }), shown(), restartShown({ run: { ...RESTART_RUN, status: "waiting" }, steps: restartSteps(["first", "tried", "written"]), result: null }), restartShown()];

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
    { name: "an ioSaying-shaped step that lost its value is a problem", run: shown({ result: { ...GOOD_RESULT, saying: null } }), problem: /result\.saying is null, expected 7/ },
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

describe("judgeRestartProbe: what a restart of the server must not change", () => {
  const cases: ReadonlyArray<{ readonly name: string; readonly run: Shown; readonly problem: RegExp | null }> = [
    { name: "a completed run whose steps each ran once and whose wait woke is good", run: restartShown(), problem: null },
    { name: "a step the replay ran again is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, executed: { ...GOOD_RESTART_RESULT.executed, first: 2 } } }), problem: /result\.executed is \{"first":2,"tried":1,"written":1,"value":11\}/ },
    { name: "a store write the replay ran again is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, executed: { ...GOOD_RESTART_RESULT.executed, written: 2, value: 12 } } }), problem: /result\.executed is .*"written":2/ },
    { name: "a store write the restart lost is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, executed: { ...GOOD_RESTART_RESULT.executed, value: null } } }), problem: /result\.executed is .*"value":null/ },
    { name: "a step journaled with another value than the store write made is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, written: 10 } }), problem: /result\.written is 10, expected 11/ },
    { name: "a store count lost by the restart is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, executed: { ...GOOD_RESTART_RESULT.executed, first: null } } }), problem: /result\.executed/ },
    { name: "a journaled step result that changed after the restart is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, first: 2 } }), problem: /result\.first is 2, expected 1/ },
    { name: "a stepTry that did not return its value is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, tried: { outcome: "failed", reason: "x" } } }), problem: /result\.tried/ },
    { name: "a wait that timed out instead of waking on the signal is a problem", run: restartShown({ result: { ...GOOD_RESTART_RESULT, woken: false } }), problem: /result\.woken is false, expected true/ },
    { name: "a step that took a second attempt is a problem", run: restartShown({ steps: restartSteps().map((s) => (s.name === "first" ? { ...s, attempts: 2 } : s)) }), problem: /step first is completed after 2 attempts/ },
    { name: "a step that did not complete is a problem", run: restartShown({ steps: restartSteps().map((s) => (s.name === "after" ? { ...s, status: "failed" } : s)) }), problem: /step after is failed after 1 attempts/ },
    { name: "a run without the step after the wait is a problem", run: restartShown({ steps: restartSteps(["first", "tried", "written", "hold"]) }), problem: /steps first,tried,written,hold, expected first,tried,written,hold,after/ },
    { name: "a run that did not complete names its status, what T3 said and its steps", run: restartShown({ run: { ...RESTART_RUN, status: "paused", detail: "boom" }, steps: restartSteps(["first"]), result: null }), problem: /ended paused \(boom\)/ },
    { name: "no result at all is a problem for every field", run: restartShown({ result: null }), problem: /result\.first is undefined/ },
  ];
  for (const c of cases) {
    test(c.name, () => {
      const problems = judgeRestartProbe(c.run);
      if (c.problem === null) assert.deepEqual(problems, []);
      else assert.ok(problems.some((p) => c.problem?.test(p)), problems.join(" | "));
    });
  }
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

  test("a restart stops the server process, starts another on the same directory and port, and waits until it answers; stop then stops the new one and removes the directory once", async () => {
    const events: string[] = [];
    let asked = 0;
    const ports: number[] = [];
    const { deps, baseDirs } = fakeServerDeps({
      pickPort: async () => 4321,
      isReady: async () => { asked += 1; return asked !== 2; },
      spawnServer: (baseDir, port) => { const n = ports.push(port); events.push(`spawn ${n}`); return { stop: async () => { events.push(`stop ${n}`); } }; },
    });
    const server = await startThrowawayServer(deps);
    writeFileSync(join(server.workflowsDir, "kept.ts"), "journaled");
    await server.restart();
    assert.deepEqual(events, ["spawn 1", "stop 1", "spawn 2"]);
    assert.deepEqual(ports, [4321, 4321]);
    assert.equal(asked, 3, "the restarted server is asked until it answers");
    assert.equal(readFileSync(join(server.workflowsDir, "kept.ts"), "utf8"), "journaled");
    assert.deepEqual(baseDirs, []);
    await server.stop();
    assert.deepEqual(events, ["spawn 1", "stop 1", "spawn 2", "stop 2"]);
    assert.equal(existsSync(server.baseDir), false);
  });

  test("a restarted server that never answers is stopped and the error carries what it printed; the directory stays for stop to remove", async () => {
    const events: string[] = [];
    let spawned = 0;
    let isUp = true;
    const { deps } = fakeServerDeps({
      isReady: async () => isUp,
      spawnServer: (baseDir) => {
        const n = (spawned += 1);
        if (n === 2) { writeFileSync(join(baseDir, "serve.log"), "Error: lock held"); isUp = false; }
        return { stop: async () => { events.push(`stop ${n}`); } };
      },
    });
    const server = await startThrowawayServer(deps);
    await assert.rejects(server.restart(), /did not answer within 1000 ms; its output ends: Error: lock held/);
    assert.deepEqual(events, ["stop 1", "stop 2"]);
    assert.ok(existsSync(server.baseDir));
    await server.stop();
    assert.equal(existsSync(server.baseDir), false);
    assert.deepEqual(events, ["stop 1", "stop 2"], "no process is stopped twice");
  });

  test("a restart whose old process cannot be stopped fails and starts nothing", async () => {
    let spawned = 0;
    const { deps } = fakeServerDeps({ spawnServer: () => { spawned += 1; return { stop: async () => { throw new Error("stuck"); } }; } });
    const server = await startThrowawayServer(deps);
    await assert.rejects(server.restart(), /stuck/);
    assert.equal(spawned, 1);
    await server.stop();
    assert.equal(existsSync(server.baseDir), false);
  });

  test("the directory is removed even when stopping the server fails", async () => {
    const { deps } = fakeServerDeps({ spawnServer: () => ({ stop: async () => { throw new Error("stuck"); } }) });
    const server = await startThrowawayServer(deps);
    await assert.rejects(server.stop(), /stuck/);
    assert.equal(existsSync(server.baseDir), false);
  });
});

type Sequence = ReadonlyArray<RunResult>;
const fakeCli = (starts: Sequence, shows: Sequence, calls: string[] = [], signal: SignalResult = { ok: true }): T3CliPort => {
  let started = 0;
  let showed = 0;
  const last = <T>(list: ReadonlyArray<T>, n: number): T => list[Math.min(n, list.length - 1)]!;
  return {
    listRuns: async (): Promise<RunsResult> => ({ ok: true, runs: [] }),
    openQuestions: async () => ({ ok: true, questions: [] }),
    showRun: async (id) => { calls.push(`show ${id}`); return last(shows, showed++); },
    startRun: async (workflow, key, input) => { calls.push(`start ${workflow} ${key} ${JSON.stringify(input)}`); return last(starts, started++); },
    addProject: async () => ({ ok: true }),
    signalChannel: async (workflow, channel) => { calls.push(`signal ${workflow} ${channel}`); return signal; },
    startThread: async () => ({ ok: false, reason: "unused" }),
    showThread: async () => ({ ok: false, reason: "unused", isMissing: false }),
    sendThread: async () => ({ ok: false, reason: "unused" }),
    withdrawQuestion: async () => ({ ok: false, reason: "unused" }),
  };
};

const sceneFor = (cli: T3CliPort, over: { readonly runTimeoutMs?: number; readonly loadTimeoutMs?: number; readonly startFails?: string; readonly restartFails?: string; readonly calls?: string[] } = {}) => {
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
    const restart = async (): Promise<void> => {
      over.calls?.push("restart server");
      if (over.restartFails !== undefined) throw new Error(over.restartFails);
    };
    return { baseDir, workflowsDir, restart, stop: async () => { stops.push(baseDir); } };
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
  test("a good scene passes: the probe file and the lib link are in the server's workflows folder, each run is keyed and carries a channel, the server restarts under the second run's wait before its channel is signalled, and the server is stopped", async () => {
    const calls: string[] = [];
    const { scene, lib, stops, workflows, logs } = sceneFor(fakeCli(GOOD_STARTS, GOOD_SHOWS, calls), { calls });
    await scene.run();
    assert.ok(existsSync(join(workflows[0]!, "engine-probe.ts")));
    assert.ok(existsSync(join(workflows[0]!, "lib")), "the lib link is made");
    assert.equal(realpathSync(join(workflows[0]!, "lib")), realpathSync(lib));
    assert.match(calls[0]!, new RegExp(`^start ${PROBE_WORKFLOW} engine-probe-\\d+ \\{"channel":"engine-probe-never-\\d+"\\}$`));
    assert.deepEqual(calls.slice(1, 3), ["show r1", "show r1"]);
    assert.match(calls[3]!, new RegExp(`^start ${RESTART_PROBE_WORKFLOW} engine-restart-probe-\\d+ \\{"channel":"engine-restart-\\d+"\\}$`));
    const channel = /"channel":"(engine-restart-\d+)"/.exec(calls[3]!)![1];
    assert.deepEqual(calls.slice(4), ["show r2", "restart server", `signal ${RESTART_PROBE_WORKFLOW} ${channel}`, "show r2"]);
    assert.equal(stops.length, 1);
    assert.match(logs[0]!, /^engine: run r1 completed through 8 steps/);
    assert.match(logs[1]!, /^engine: run r2 completed after the server restarted under its wait, result /);
  });

  test("a run that replayed a step after the restart fails the scene with the step counts and still stops the server", async () => {
    const replayed = restartShown({ result: { ...GOOD_RESTART_RESULT, executed: { ...GOOD_RESTART_RESULT.executed, first: 2 } } });
    const { scene, stops } = sceneFor(fakeCli(GOOD_STARTS, [...GOOD_SHOWS.slice(0, 3), replayed]));
    await assert.rejects(scene.run(), /the engine adapter across a restart of the T3 server: result\.executed is \{"first":2,"tried":1,"written":1,"value":11\}/);
    assert.equal(stops.length, 1);
  });

  test("a restart run that ends before it ever waits fails the scene without restarting or signalling", async () => {
    const calls: string[] = [];
    const failed = restartShown({ run: { ...RESTART_RUN, status: "paused", detail: "boom" }, steps: restartSteps(["first"]), result: null });
    const { scene, stops } = sceneFor(fakeCli(GOOD_STARTS, [...GOOD_SHOWS.slice(0, 2), failed], calls), { calls });
    await assert.rejects(scene.run(), /across a restart of the T3 server: run r2 ended paused \(boom\)/);
    assert.deepEqual(calls.filter((c) => c === "restart server" || c.startsWith("signal")), []);
    assert.equal(stops.length, 1);
  });

  test("a server that does not come back fails the scene with its reason, signals nothing and stops the server", async () => {
    const calls: string[] = [];
    const { scene, stops } = sceneFor(fakeCli(GOOD_STARTS, GOOD_SHOWS, calls), { calls, restartFails: "the throwaway T3 server did not answer within 90000 ms" });
    await assert.rejects(scene.run(), /did not answer within 90000 ms/);
    assert.deepEqual(calls.filter((c) => c.startsWith("signal")), []);
    assert.equal(stops.length, 1);
  });

  test("a signal the CLI refuses fails the scene with the channel and the reason", async () => {
    const { scene, stops } = sceneFor(fakeCli(GOOD_STARTS, GOOD_SHOWS, [], { ok: false, reason: "exit 1: no such channel" }));
    await assert.rejects(scene.run(), /signal engine-restart-\d+ after the restart: exit 1: no such channel/);
    assert.equal(stops.length, 1);
  });

  test("a restart run that is still waiting after the signal fails after the run timeout", async () => {
    const stuck = restartShown({ run: { ...RESTART_RUN, status: "waiting", detail: "hold" }, steps: restartSteps(["first", "tried", "written"]), result: null });
    const { scene, stops } = sceneFor(fakeCli(GOOD_STARTS, [...GOOD_SHOWS.slice(0, 2), stuck]), { runTimeoutMs: 500 });
    await assert.rejects(scene.run(), /run r2 is still waiting \(hold\) after 500 ms/);
    assert.equal(stops.length, 1);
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
    const { scene, stops } = sceneFor(fakeCli([refusing, refusing, ...GOOD_STARTS], GOOD_SHOWS, calls));
    await scene.run();
    assert.equal(calls.filter((c) => c.startsWith("start")).length, 4);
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
    const made = sceneFor(fakeCli(GOOD_STARTS, GOOD_SHOWS));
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
