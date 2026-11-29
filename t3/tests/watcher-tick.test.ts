// The cf-watcher tick on the fake engine (lib/watcher-tick.ts): the `shift` and `thread` steps, the store key of the shift's
// thread, the way a skipped or failed tick ends, and a replay of the `thread` step after a crash.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import * as watch from "../workflows/lib/watch.ts";
import * as thread from "../workflows/lib/watcher-thread.ts";
import { createWatcherTick, type WatcherTickSchemas } from "../workflows/lib/watcher-tick.ts";
import type { Flow, Sch } from "../workflows/lib/ports/engine.ts";
import { bareEngine, type CrashPoint, type RunOutcome } from "./fakes/engine.ts";
import { FakeHost } from "./fakes/host.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";

const CONFIG = "/fake/host/scene/config";
const KEY = "cf/watcher/thread/night/2026-11-28";
// 00:00 in Asia/Singapore: the night shift of 2026-11-28.
const NIGHT_AT = "2026-11-28T16:00:00.000Z";
const NIGHT_AND_DAY = { instanceId: "claudeAgent", model: "claude-opus-5-5", shifts: [{ name: "night", from: "22:00", to: "08:00" }, { name: "day", from: "08:00", to: "22:00" }] };
const IDLE = { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, lastReply: null };
const BUSY = { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, lastReply: null };
const SCHEMAS: WatcherTickSchemas = { found: {} as Sch<never>, tended: {} as Sch<never>, override: {} as Sch<never>, string: {} as Sch<string>, lease: {} as Sch<never> };

type Scene = { readonly engine: ReturnType<typeof bareEngine>; readonly t3: FakeT3Cli; readonly host: FakeHost; readonly logs: string[] };

const scene = (over: { readonly watcher?: unknown; readonly repo?: unknown; readonly at?: string } = {}): Scene => {
  const host = new FakeHost();
  host.writeFile(`${CONFIG}/alerts.json`, JSON.stringify({ timezone: "Asia/Singapore" }));
  if (over.watcher !== null) host.writeFile(`${CONFIG}/watcher.json`, JSON.stringify(over.watcher ?? NIGHT_AND_DAY));
  if (over.repo !== null) host.writeFile(`${CONFIG}/repos/code-factory.json`, JSON.stringify(over.repo ?? { project: "/factory/repos/code-factory" }));
  return { engine: bareEngine(), t3: new FakeT3Cli(), host, logs: [] };
};

const run = (s: Scene, at = NIGHT_AT, onLog: (line: string) => void = () => {}): Promise<RunOutcome> => {
  const tick = createWatcherTick({
    engine: s.engine.engine, schemas: SCHEMAS, policy, watch, thread, host: s.host, t3cli: s.t3, configDir: CONFIG,
    now: () => new Date(at), log: (line) => { s.logs.push(line); onLog(line); },
  });
  return s.engine.runWorkflow("run-1", tick.body as () => Flow<unknown>, function* () {});
};

test("the first tick of an open cron shift starts the thread, keeps its id under the shift's key and ends at once", async () => {
  const s = scene();
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "started thread thread-1 for shift night 2026-11-28", restarts: 0 });
  assert.equal(s.engine.store.get(KEY), "thread-1");
  assert.deepEqual(s.engine.stepNames(), ["shift:step", "thread:step"]);
  assert.equal(s.t3.startedThreads.length, 1);
  assert.equal(s.t3.startedThreads[0]!.project, "/factory/repos/code-factory");
  assert.deepEqual(s.t3.startedThreads[0]!.model, { instanceId: "claudeAgent", model: "claude-opus-5-5" });
  assert.equal(s.engine.agentCalls.length, 0);
});

test("the next tick wakes the stored idle thread, starts nothing and leaves the key as it was", async () => {
  const s = scene();
  s.engine.store.set(KEY, "thread-9");
  s.t3.holdingThread("thread-9", IDLE);
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "woke thread thread-9", restarts: 0 });
  assert.deepEqual(s.t3.sentToThreads, [{ threadId: "thread-9", message: `wake: tick at ${NIGHT_AT}` }]);
  assert.deepEqual(s.t3.startedThreads, []);
  assert.equal(s.engine.store.get(KEY), "thread-9");
});

test("a tick that finds the thread in a turn sends nothing, ends completed (no cf-watch alert) and leaves the key", async () => {
  const s = scene();
  s.engine.store.set(KEY, "thread-9");
  s.t3.holdingThread("thread-9", BUSY);
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "thread thread-9 is in a turn; no wake sent", restarts: 0 });
  assert.deepEqual(s.t3.sentToThreads, []);
  assert.deepEqual(s.t3.startedThreads, []);
  assert.equal(s.engine.store.get(KEY), "thread-9");
});

test("a thread that cannot be read ends the tick stopped: nothing is started and the key stays", async () => {
  const s = scene();
  s.engine.store.set(KEY, "thread-9");
  s.t3.hanging();
  const outcome = await run(s);
  assert.equal(outcome.status, "stopped");
  assert.match(outcome.reason ?? "", /^thread thread-9 cannot be read, not replaced: timed out/);
  assert.deepEqual(s.t3.startedThreads, []);
  assert.equal(s.engine.store.get(KEY), "thread-9");
});

test("a thread the server no longer knows is replaced and the key is overwritten with the new id", async () => {
  const s = scene();
  s.engine.store.set(KEY, "thread-lost");
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "restarted thread thread-1 for shift night 2026-11-28", restarts: 0 });
  assert.equal(s.engine.store.get(KEY), "thread-1");
  assert.equal(s.t3.startedThreads.length, 1);
});

test("a thread that cannot be started ends the tick stopped and writes no key", async () => {
  const s = scene();
  s.t3.exiting("Error: no such project");
  const outcome = await run(s);
  assert.equal(outcome.status, "stopped");
  assert.match(outcome.reason ?? "", /^cannot start the thread of shift night 2026-11-28: exit 1: Error: no such project/);
  assert.equal(s.engine.store.has(KEY), false);
});

test("a wake that cannot be sent ends the tick stopped, starts nothing and keeps the key", async () => {
  const s = scene();
  s.engine.store.set(KEY, "thread-9");
  s.t3.holdingThread("thread-9", IDLE);
  s.t3.sendThread = async () => ({ ok: false, reason: "exit 1: server down" });
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "stopped", reason: "cannot wake thread thread-9: exit 1: server down", restarts: 0 });
  assert.deepEqual(s.t3.startedThreads, []);
  assert.equal(s.engine.store.get(KEY), "thread-9");
});

test("outside every shift the tick ends stopped `no open shift` at the shift step and touches no thread", async () => {
  const s = scene({ watcher: { ...NIGHT_AND_DAY, shifts: [{ name: "day", from: "08:00", to: "22:00" }] } });
  s.engine.store.set(KEY, "thread-9");
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "stopped", reason: "no open shift", restarts: 0 });
  assert.deepEqual(s.engine.stepNames(), ["shift:step"]);
  assert.equal(s.t3.calls, 0);
  assert.ok(s.engine.logs.some((l) => l.includes("no shift")), s.engine.logs.join("\n"));
});

test("a shift held by someone else or switched off ends the tick stopped `no open shift` and touches no thread", async () => {
  for (const holder of ["none", "thr-manual"]) {
    const s = scene();
    s.engine.store.set("cf/shift/watcher", { until: "2026-11-29T00:00:00.000Z", holder });
    const outcome = await run(s);
    assert.deepEqual(outcome, { status: "stopped", reason: "no open shift", restarts: 0 }, holder);
    assert.deepEqual(s.engine.stepNames(), ["shift:step"], holder);
    assert.equal(s.t3.calls, 0, holder);
    assert.ok(s.engine.logs.some((l) => l.includes(`held by ${holder}`)), s.engine.logs.join("\n"));
  }
});

test("an override that hands the shift back to cron is an open shift", async () => {
  const s = scene();
  s.engine.store.set("cf/shift/watcher", { holder: "cron" });
  assert.equal((await run(s)).status, "completed");
});

test("a broken config ends the tick stopped with the reason and touches no thread", async () => {
  const cases: ReadonlyArray<[string, Scene, RegExp]> = [
    ["no watcher.json", scene({ watcher: null }), /^cannot read the shift: cannot read .*watcher\.json/],
    ["bad watcher.json", scene({ watcher: { instanceId: "", model: "m", shifts: [] } }), /^cannot read the shift: watcher\.json: instanceId/],
    ["no project", scene({ repo: {} }), /^cannot read the shift: config\/repos\/code-factory\.json has no project/],
    ["no repos directory", scene({ repo: null }), /^cannot read the shift: cannot list .*repos/],
  ];
  for (const [name, s, reason] of cases) {
    const outcome = await run(s);
    assert.equal(outcome.status, "stopped", name);
    assert.match(outcome.reason ?? "", reason, name);
    assert.equal(s.t3.calls, 0, name);
  }
});

// The server dies after the thread was started and its key written, before the `thread` step was journaled: T3 runs the step again.
test("a replay of the thread step reads the stored key first: the idle thread is woken, no second thread starts", async () => {
  const s = scene();
  s.t3.isNewThreadIdle = true;
  s.engine.crash = { at: "thread", when: "after-effect" } satisfies CrashPoint;
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "woke thread thread-1", restarts: 1 });
  assert.equal(s.t3.startedThreads.length, 1);
  assert.deepEqual(s.t3.sentToThreads, [{ threadId: "thread-1", message: `wake: tick at ${NIGHT_AT}` }]);
  assert.equal(s.engine.store.get(KEY), "thread-1");
});

test("a replay of the thread step that finds the thread still in its first turn starts nothing and sends nothing", async () => {
  const s = scene();
  s.engine.crash = { at: "thread", when: "after-effect" };
  const outcome = await run(s);
  assert.equal(outcome.status, "completed");
  assert.equal(outcome.restarts, 1);
  assert.equal(s.t3.startedThreads.length, 1);
  assert.deepEqual(s.t3.sentToThreads, []);
});

test("a replay after the thread step was journaled touches no thread and returns what the step returned", async () => {
  const s = scene();
  s.engine.crash = { at: "thread", when: "after-journal" };
  const outcome = await run(s);
  assert.deepEqual(outcome, { status: "completed", result: "started thread thread-1 for shift night 2026-11-28", restarts: 1 });
  assert.equal(s.t3.startedThreads.length, 1);
  assert.equal(s.t3.calls, 1);
});

test("a replay after the shift step was journaled does not read the shift again", async () => {
  const s = scene();
  s.engine.crash = { at: "shift", when: "after-journal" };
  const outcome = await run(s);
  assert.equal(outcome.status, "completed");
  assert.equal(outcome.restarts, 1);
  assert.equal(s.engine.logs.filter((l) => l.includes("held by cron")).length, 1);
});

test("a tick that finds cf-tg starting the shift's thread starts nothing, leaves the key and the lease, and ends stopped", async () => {
  const s = scene();
  const until = new Date(Date.parse(NIGHT_AT) + 60_000).toISOString();
  s.engine.store.set("cf/watcher/thread-lease/night/2026-11-28", { holder: "cf-tg", until });
  const outcome = await run(s);
  assert.deepEqual(outcome, {
    status: "stopped", reason: `cf-tg is starting the thread of shift night 2026-11-28 (lease until ${until}); none started here`, restarts: 0,
  });
  assert.deepEqual(s.t3.startedThreads, []);
  assert.equal(s.engine.store.has(KEY), false);
  assert.deepEqual(s.engine.store.get("cf/watcher/thread-lease/night/2026-11-28"), { holder: "cf-tg", until });
});

test("a thread that cf-tg started between this tick's look and its start is not replaced: no second thread, no wake, the key stays", async () => {
  const s = scene();
  const outcome = await run(s, NIGHT_AT, (line) => { if (line.includes("action start")) s.engine.store.set(KEY, "thread-7"); });
  assert.deepEqual(outcome, { status: "completed", result: "thread thread-7 of shift night 2026-11-28 was started by cf-tg meanwhile; no wake sent", restarts: 0 });
  assert.deepEqual(s.t3.startedThreads, []);
  assert.deepEqual(s.t3.sentToThreads, []);
  assert.equal(s.engine.store.get(KEY), "thread-7");
});

test("the lease of a finished start is given back: the shift's key is written, the next tick wakes", async () => {
  const s = scene();
  await run(s);
  assert.deepEqual(s.engine.store.get("cf/watcher/thread-lease/night/2026-11-28"), { holder: "cf-watcher", until: NIGHT_AT });
});
