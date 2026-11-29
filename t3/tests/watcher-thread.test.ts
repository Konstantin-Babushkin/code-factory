// What one cf-watcher@2 tick does with the shift's thread, on the fake t3 CLI: wake, busy, must-start, and the cases around them; and
// the one leased start of a shift's thread (L69) that cf-watcher and cf-tg share, on the fake engine.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { CRON_HOLDER, type ActiveShift } from "../workflows/lib/policy.ts";
import {
  startShiftThread, tendShiftThread, type ShiftThreadOutcome, type ShiftThreadTick, type ThreadStartOutcome, type ThreadStartRequest,
} from "../workflows/lib/watcher-thread.ts";
import type { Flow, Sch } from "../workflows/lib/ports/engine.ts";
import type { ThreadStart } from "../workflows/lib/ports/t3cli.ts";
import { bareEngine } from "./fakes/engine.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";

const SHIFT: ActiveShift = { name: "night", holder: CRON_HOLDER, date: "2026-11-28" };
const AT = "2026-11-28T16:00:00.000Z";
const MODEL = { instanceId: "claudeAgent", model: "claude-opus-5-5" };
const IDLE = { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, lastReply: null };
const BUSY = { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, lastReply: null };

const tick = (storedThread: string | null, at = AT): ShiftThreadTick => ({ shift: SHIFT, at, storedThread });
const tend = async (t3cli: FakeT3Cli, storedThread: string | null, at = AT): Promise<{ outcome: ShiftThreadOutcome; lines: string[] }> => {
  const lines: string[] = [];
  const outcome = await tendShiftThread({ t3cli, log: (line) => lines.push(line), policy }, tick(storedThread, at));
  return { outcome, lines };
};

test("no thread stored: the tick says a thread must start and touches nothing", async () => {
  const t3 = new FakeT3Cli();
  const { outcome, lines } = await tend(t3, null);
  assert.deepEqual(outcome, { kind: "must-start", isRestart: false });
  assert.equal(t3.calls, 0);
  assert.ok(lines.some((l) => l.includes("seen none, action start")), lines.join("\n"));
});

test("a stored thread that is idle gets `wake: tick at <iso>` and nothing is started", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "woke", text: "woke thread thread-9" });
  assert.deepEqual(t3.sentToThreads, [{ threadId: "thread-9", message: `wake: tick at ${AT}` }]);
  assert.deepEqual(t3.startedThreads, []);
});

test("a stored thread in a turn gets nothing: the outcome is busy with the reason", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", BUSY);
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "busy", text: "thread thread-9 is in a turn; no wake sent" });
  assert.deepEqual(t3.sentToThreads, []);
  assert.deepEqual(t3.startedThreads, []);
});

test("a stored thread the server no longer knows must be replaced: the tick says restart", async () => {
  const t3 = new FakeT3Cli();
  const { outcome, lines } = await tend(t3, "thread-lost");
  assert.deepEqual(outcome, { kind: "must-start", isRestart: true });
  assert.deepEqual(t3.startedThreads, []);
  assert.ok(lines.some((l) => l.includes("seen gone, action restart")), lines.join("\n"));
});

test("a thread that cannot be read is left alone: no second watcher is asked for", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  t3.hanging();
  const { outcome } = await tend(t3, "thread-9");
  assert.equal(outcome.kind, "skipped");
  assert.match("text" in outcome ? outcome.text : "", /^thread thread-9 cannot be read, not replaced: timed out/);
  assert.deepEqual(t3.startedThreads, []);
  assert.deepEqual(t3.sentToThreads, []);
});

test("a wake that cannot be sent fails the tick and starts no other thread", async () => {
  const t3 = new FakeT3Cli();
  t3.holdingThread("thread-9", IDLE);
  const send = t3.sendThread.bind(t3);
  t3.sendThread = async (id, message) => (await send(id, message), { ok: false, reason: "exit 1: server down" });
  const { outcome } = await tend(t3, "thread-9");
  assert.deepEqual(outcome, { kind: "failed", text: "cannot wake thread thread-9: exit 1: server down" });
  assert.deepEqual(t3.startedThreads, []);
});

const KEY = "cf/watcher/thread/night/2026-11-28";
const LEASE_KEY = "cf/watcher/thread-lease/night/2026-11-28";
const NOW_MS = Date.parse(AT);
const SCHEMAS = { string: {} as Sch<string>, lease: {} as Sch<never> };
const REQUEST: ThreadStartRequest = { shift: SHIFT, holder: "cf-watcher", seen: null, at: AT, project: "/factory/repos/code-factory", model: MODEL };

const startWith = async (
  engine: ReturnType<typeof bareEngine>, t3: Pick<FakeT3Cli, "startThread">, request: Partial<ThreadStartRequest> = {}, nowMs = NOW_MS,
): Promise<ThreadStartOutcome> => {
  const outcome = await engine.runWorkflow("start", function* (): Flow<ThreadStartOutcome> {
    return yield* startShiftThread({ engine: engine.engine, policy, t3cli: t3, schemas: SCHEMAS, now: () => nowMs }, { ...REQUEST, ...request });
  }, function* () {});
  assert.equal(outcome.status, "completed", outcome.reason);
  return outcome.result as ThreadStartOutcome;
};

test("a start sends the full brief, the project and the model, keeps the new id under the shift's key and gives the lease back", async () => {
  const engine = bareEngine();
  const t3 = new FakeT3Cli();
  assert.deepEqual(await startWith(engine, t3), { kind: "started", threadId: "thread-1" });
  const [started] = t3.startedThreads;
  assert.equal(started!.project, "/factory/repos/code-factory");
  assert.equal(started!.title, "cf-watcher: night 2026-11-28");
  assert.deepEqual(started!.model, MODEL);
  assert.match(started!.message, /whole shift `night` of 2026-11-28/);
  assert.equal(engine.store.get(KEY), "thread-1");
  assert.deepEqual(engine.store.get(LEASE_KEY), { holder: "cf-watcher", until: AT });
  assert.ok(engine.logs.some((l) => l.includes("cf-watcher: shift night 2026-11-28: started thread thread-1")), engine.logs.join("\n"));
});

test("a thread the caller saw gone is replaced: the new id overwrites the stored one", async () => {
  const engine = bareEngine();
  engine.store.set(KEY, "thread-lost");
  const t3 = new FakeT3Cli();
  assert.deepEqual(await startWith(engine, t3, { seen: "thread-lost" }), { kind: "started", threadId: "thread-1" });
  assert.equal(engine.store.get(KEY), "thread-1");
});

test("a key that changed since the caller looked means another run started the thread: nothing starts and the lease is given back", async () => {
  const engine = bareEngine();
  engine.store.set(KEY, "thread-7");
  const t3 = new FakeT3Cli();
  assert.deepEqual(await startWith(engine, t3, { holder: "cf-tg", seen: null }), { kind: "already-started", threadId: "thread-7" });
  assert.deepEqual(await startWith(engine, t3, { holder: "cf-tg", seen: "thread-lost" }), { kind: "already-started", threadId: "thread-7" });
  assert.deepEqual(t3.startedThreads, []);
  assert.equal(engine.store.get(KEY), "thread-7");
  assert.deepEqual(engine.store.get(LEASE_KEY), { holder: "cf-tg", until: AT });
  assert.ok(engine.logs.some((l) => l.includes("thread thread-7 was started meanwhile")), engine.logs.join("\n"));
});

test("a live lease of another holder starts nothing, touches neither the key nor the lease, and names the holder", async () => {
  const engine = bareEngine();
  const until = new Date(NOW_MS + 30_000).toISOString();
  engine.store.set(LEASE_KEY, { holder: "cf-tg", until });
  const t3 = new FakeT3Cli();
  assert.deepEqual(await startWith(engine, t3), { kind: "leased", holder: "cf-tg", until });
  assert.equal(t3.calls, 0);
  assert.equal(engine.store.has(KEY), false);
  assert.deepEqual(engine.store.get(LEASE_KEY), { holder: "cf-tg", until });
});

test("an expired lease, a crashed holder's, is taken over", async () => {
  const engine = bareEngine();
  engine.store.set(LEASE_KEY, { holder: "cf-tg", until: new Date(NOW_MS - 1).toISOString() });
  assert.deepEqual(await startWith(engine, new FakeT3Cli()), { kind: "started", threadId: "thread-1" });
});

test("a thread that cannot be started writes no key and gives the lease back, so the next try can start", async () => {
  const engine = bareEngine();
  const t3 = new FakeT3Cli();
  t3.exiting("Error: no such project");
  const failed = await startWith(engine, t3);
  assert.equal(failed.kind, "failed");
  assert.match(failed.kind === "failed" ? failed.reason : "", /exit 1: Error: no such project/);
  assert.equal(engine.store.has(KEY), false);
  assert.deepEqual(engine.store.get(LEASE_KEY), { holder: "cf-watcher", until: AT });
  assert.deepEqual(await startWith(engine, new FakeT3Cli(), { holder: "cf-tg" }), { kind: "started", threadId: "thread-1" });
});

// The fix of T-0227: a cf-watcher tick and a cf-tg cycle both saw no thread, and the one `t3 thread start` takes seconds.
test("two runs that both saw no thread start exactly one between them: the other stands down and the key names the one thread", async () => {
  const first = bareEngine();
  const second = bareEngine();
  Object.defineProperty(second, "store", { value: first.store });
  const t3 = new FakeT3Cli();
  let release: () => void = () => {};
  const startedHere = new Promise<void>((resolve) => { release = resolve; });
  let isStarting = false;
  const started = t3.startThread.bind(t3);
  t3.startThread = async (request: ThreadStart) => {
    isStarting = true;
    await startedHere;
    return started(request);
  };
  const a = startWith(first, t3, { holder: "cf-watcher" });
  while (!isStarting) await new Promise((resolve) => setImmediate(resolve));
  const b = await startWith(second, t3, { holder: "cf-tg" });
  assert.equal(b.kind, "leased");
  release();
  assert.deepEqual(await a, { kind: "started", threadId: "thread-1" });
  assert.equal(t3.startedThreads.length, 1);
  assert.equal(first.store.get(KEY), "thread-1");
  const c = await startWith(second, t3, { holder: "cf-tg", seen: null });
  assert.deepEqual(c, { kind: "already-started", threadId: "thread-1" });
  assert.equal(t3.startedThreads.length, 1);
});
