// What one cf-watcher@2 tick does with the shift's thread, on the fake t3 CLI: start, wake, busy, restart, and the cases
// around them. The store read/write is cf-watcher.ts; here the tick is "the id the store holds" in, "the id to keep" out.
import assert from "node:assert/strict";
import { test } from "node:test";

import { CRON_HOLDER, type ActiveShift } from "../workflows/lib/policy.ts";
import { tendShiftThread, type ShiftThreadOutcome, type ShiftThreadTick } from "../workflows/lib/watcher-thread.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";

const SHIFT: ActiveShift = { name: "night", holder: CRON_HOLDER, date: "2026-11-28" };
const AT = "2026-11-28T16:00:00.000Z";
const MODEL = { instanceId: "claudeAgent", model: "claude-opus-5-5" };
const IDLE = { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access" };
const BUSY = { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access" };

const tick = (storedThread: string | null, at = AT): ShiftThreadTick => ({ shift: SHIFT, at, project: "/factory/repos/code-factory", model: MODEL, storedThread });
const tend = async (t3cli: FakeT3Cli, storedThread: string | null, at = AT): Promise<{ outcome: ShiftThreadOutcome; lines: string[] }> => {
  const lines: string[] = [];
  const outcome = await tendShiftThread({ t3cli, log: (line) => lines.push(line) }, tick(storedThread, at));
  return { outcome, lines };
};

test("no thread stored: one thread starts with the full brief, the project and the model, and its id is kept", async () => {
  const t3 = new FakeT3Cli();
  const { outcome, lines } = await tend(t3, null);
  assert.deepEqual(outcome, { kind: "started", keep: "thread-1", text: "started thread thread-1 for shift night 2026-11-28" });
  assert.equal(t3.startedThreads.length, 1);
  const [started] = t3.startedThreads;
  assert.equal(started!.project, "/factory/repos/code-factory");
  assert.equal(started!.title, "cf-watcher: night 2026-11-28");
  assert.deepEqual(started!.model, MODEL);
  assert.match(started!.message, /whole shift `night` of 2026-11-28/);
  assert.deepEqual(t3.sentToThreads, []);
  assert.ok(lines.some((l) => l.includes("seen none, action start")), lines.join("\n"));
  assert.ok(lines.some((l) => l.includes("started: started thread thread-1")), lines.join("\n"));
});

test("a stored thread that is idle gets `wake: tick at <iso>` and nothing is started; the stored id stays", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "woke", keep: null, text: "woke thread thread-9" });
  assert.deepEqual(t3.sentToThreads, [{ threadId: "thread-9", message: `wake: tick at ${AT}` }]);
  assert.deepEqual(t3.startedThreads, []);
});

test("a stored thread in a turn gets nothing: the tick is skipped with the reason", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", BUSY);
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "skipped", keep: null, text: "thread thread-9 is in a turn; no wake sent" });
  assert.deepEqual(t3.sentToThreads, []);
  assert.deepEqual(t3.startedThreads, []);
});

test("a stored thread the server no longer knows is replaced: a new thread starts and its id replaces the stored one", async () => {
  const t3 = new FakeT3Cli();
  const { outcome, lines } = await tend(t3, "thread-lost");
  assert.deepEqual(outcome, { kind: "restarted", keep: "thread-1", text: "restarted thread thread-1 for shift night 2026-11-28" });
  assert.equal(t3.startedThreads.length, 1);
  assert.deepEqual(t3.sentToThreads, []);
  assert.ok(lines.some((l) => l.includes("seen gone, action restart")), lines.join("\n"));
});

test("a thread that cannot be read is left alone: no second watcher is started", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  t3.hanging();
  const { outcome } = await tend(t3, "thread-9");
  assert.equal(outcome.kind, "skipped");
  assert.equal(outcome.keep, null);
  assert.match(outcome.text, /^thread thread-9 cannot be read, not replaced: timed out/);
  assert.deepEqual(t3.startedThreads, []);
  assert.deepEqual(t3.sentToThreads, []);
});

test("a thread that cannot be started fails the tick and keeps no id", async () => {
  const t3 = new FakeT3Cli();
  t3.exiting("Error: no such project");
  const { outcome } = await tend(t3, null);
  assert.equal(outcome.kind, "failed");
  assert.equal(outcome.keep, null);
  assert.match(outcome.text, /^cannot start the thread of shift night 2026-11-28: exit 1: Error: no such project/);
});

test("a wake that cannot be sent fails the tick and starts no other thread", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  const send = t3.sendThread.bind(t3);
  t3.sendThread = async (id, message) => (await send(id, message), { ok: false, reason: "exit 1: server down" });
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "failed", keep: null, text: "cannot wake thread thread-9: exit 1: server down" });
  assert.deepEqual(t3.startedThreads, []);
});

test("a long reason is cut to its end", async () => {
  const t3 = new FakeT3Cli();
  t3.exiting(`${"x".repeat(500)}the end`);
  const { outcome } = await tend(t3, null);
  assert.ok(outcome.text.endsWith("the end") && outcome.text.length < 300, outcome.text);
});

test("the ticks of a shift: the first starts the thread, the next wakes that same thread once it is idle, the one in a turn is skipped", async () => {
  const t3 = new FakeT3Cli();
  let stored: string | null = null;
  const run = async (at: string): Promise<ShiftThreadOutcome> => {
    const { outcome } = await tend(t3, stored, at);
    if (outcome.keep !== null) stored = outcome.keep;
    return outcome;
  };
  assert.equal((await run("2026-11-28T16:00:00.000Z")).kind, "started");
  assert.equal((await run("2026-11-28T16:20:00.000Z")).kind, "skipped");
  t3.holdingThread("thread-1", IDLE);
  assert.equal((await run("2026-11-28T16:40:00.000Z")).kind, "woke");
  t3.holdingThread("thread-1", BUSY);
  assert.equal((await run("2026-11-28T17:00:00.000Z")).kind, "skipped");
  t3.holdingThread("thread-1", IDLE);
  assert.equal((await run("2026-11-28T17:20:00.000Z")).kind, "woke");
  assert.equal(t3.startedThreads.length, 1);
  assert.deepEqual(t3.sentToThreads.map((s) => s.message), ["wake: tick at 2026-11-28T16:40:00.000Z", "wake: tick at 2026-11-28T17:20:00.000Z"]);
});

test("a replayed tick with the id already stored never starts a second thread for the shift", async () => {
  const t3 = new FakeT3Cli();
  const first = await tend(t3, null);
  const replay = await tend(t3, first.outcome.keep);
  assert.equal(replay.outcome.kind, "skipped");
  assert.equal(t3.startedThreads.length, 1);
});

test("a lost thread is replaced once: the tick after the restart sees the new id", async () => {
  const t3 = new FakeT3Cli();
  const restarted = await tend(t3, "thread-lost");
  t3.holdingThread(restarted.outcome.keep!, IDLE);
  const next = await tend(t3, restarted.outcome.keep);
  assert.equal(next.outcome.kind, "woke");
  assert.equal(t3.startedThreads.length, 1);
});
