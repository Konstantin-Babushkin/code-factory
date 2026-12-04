// The cf-tg tick on the fake engine (lib/chat-tick.ts, lib/chat-cycle.ts) with a virtual clock: the operator's messages, the
// shift's thread and Telegram are scripted, time moves only when everything waits (a long poll, a 4 s pause, a turn that ends).
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import * as tg from "../workflows/lib/tg.ts";
import * as watch from "../workflows/lib/watch.ts";
import * as thread from "../workflows/lib/watcher-thread.ts";
import { textDigest } from "../workflows/lib/chat-digest.ts";
import { TELEGRAM_CALL_TIMEOUT_MS } from "../workflows/lib/ports/telegram.ts";
import { createChatTick, isIdle, type ChatTickSchemas } from "../workflows/lib/chat-tick.ts";
import type { CycleReport } from "../workflows/lib/chat-cycle.ts";
import { createWatcherTick, type WatcherTickSchemas } from "../workflows/lib/watcher-tick.ts";
import type { ThreadInfo, ThreadMessage } from "../workflows/lib/ports/t3cli.ts";
import type { Flow, Sch } from "../workflows/lib/ports/engine.ts";
import type { TelegramUpdate } from "../workflows/lib/ports/telegram.ts";
import { bareEngine, type CrashPoint, type RunOutcome } from "./fakes/engine.ts";
import { FakeHost } from "./fakes/host.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";
import { FakeTelegram } from "./fakes/telegram.ts";

const CONFIG = "/fake/host/scene/config";
const CHAT = "-1001";
const OPERATOR = "42";
const STATE_KEY = "cf/tg/state";
const DAY_THREAD_KEY = "cf/watcher/thread/day/2026-11-29";
const DAY_LOG_KEY = "cf/watcher/log/day/2026-11-29/telegram";
// 12:00 in Asia/Singapore: the day shift of 2026-11-29.
const NOON = Date.parse("2026-11-29T04:00:00.000Z");
const DAY_AND_NIGHT = { instanceId: "claudeAgent", model: "claude-opus-5-5", shifts: [{ name: "night", from: "22:00", to: "08:00" }, { name: "day", from: "08:00", to: "22:00" }] };
const NIGHT_ONLY = { ...DAY_AND_NIGHT, shifts: [{ name: "night", from: "22:00", to: "08:00" }] };
const SCHEMAS = { cycled: {}, state: {}, log: {}, override: {}, string: {}, lease: {} } as unknown as ChatTickSchemas;
const SECS = 1000;

const idle = (latestRunId: string, messages: ReadonlyArray<ThreadMessage>, status = "completed"): ThreadInfo => ({
  status, hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId, messages,
});
const busy = (latestRunId: string, messages: ReadonlyArray<ThreadMessage> = []): ThreadInfo => ({
  status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access", latestRunId, messages,
});

const operator = (updateId: number, text: string, over: { chatId?: string; fromId?: string } = {}): TelegramUpdate => ({
  updateId, message: { messageId: updateId * 10, chatId: over.chatId ?? CHAT, fromId: over.fromId ?? OPERATOR, text },
});

type Timer = { readonly at: number; readonly order: number; readonly fire: () => void };

class World {
  ms = NOON;
  readonly engine = bareEngine();
  readonly t3 = new FakeT3Cli();
  readonly telegram = new FakeTelegram();
  readonly host = new FakeHost();
  readonly logs: string[] = [];
  readonly typedAt: number[] = [];
  // How long a turn of the watcher thread takes, and what the agent answers (null: the turn ends without a reply).
  turnMs = 20 * SECS;
  turnStatus = "completed";
  // How long the thread sits idle between a turn and the turn queued behind it.
  turnGapMs = 0;
  // How long every call to T3 or Telegram takes (a slow server); a call is cut off by its own timeout, `tg.CALL_MS`, in real life.
  callMs = 0;
  private holders = 0;
  engine2: ReturnType<typeof bareEngine> | null = null;
  agentReply = (message: string): string | null => `answer to ${message}`;
  private timers: Timer[] = [];
  private seq = 0;
  private runs = 0;
  // What each thread has said so far, the turns that wait for the thread to be free, and the threads that are in a turn.
  private readonly transcripts = new Map<string, ThreadMessage[]>();
  private readonly waitingTurns = new Map<string, Array<{ run: string; text: string; reply: string | null }>>();
  private readonly inTurn = new Set<string>();
  // Runs once, right before a message is sent to the thread: a wake turn that starts after the bridge's last look at the thread.
  beforeSend: ((threadId: string) => void) | null = null;

  constructor(over: { alerts?: Record<string, unknown> | null; watcher?: unknown; repo?: unknown } = {}) {
    if (over.alerts !== null) {
      this.host.writeFile(`${CONFIG}/alerts.json`, JSON.stringify(over.alerts ?? {
        timezone: "Asia/Singapore", chatId: CHAT, telegramChatTokenFile: "/secrets/chat-bot", telegramOperatorId: OPERATOR,
      }));
    }
    if (over.watcher !== null) this.host.writeFile(`${CONFIG}/watcher.json`, JSON.stringify(over.watcher ?? DAY_AND_NIGHT));
    if (over.repo !== null) this.host.writeFile(`${CONFIG}/repos/code-factory.json`, JSON.stringify(over.repo ?? { project: "/factory/repos/code-factory" }));
    this.telegram.longPoll = async (seconds, woken) => {
      await Promise.race([this.sleep(seconds * SECS), woken]);
    };
    this.telegram.onSent = (kind) => { if (kind === "typing") this.typedAt.push(this.ms); };
    const slow = async (): Promise<void> => { if (this.callMs > 0) await this.sleep(this.callMs); };
    const showThread = this.t3.showThread.bind(this.t3);
    this.t3.showThread = async (threadId, count) => { await slow(); return showThread(threadId, count); };
    const sendMessage = this.telegram.sendMessage.bind(this.telegram);
    this.telegram.sendMessage = async (chatId, text, replyTo) => { await slow(); return sendMessage(chatId, text, replyTo); };
    const sendTyping = this.telegram.sendTyping.bind(this.telegram);
    this.telegram.sendTyping = async (chatId) => { await slow(); return sendTyping(chatId); };
    const sendThread = this.t3.sendThread.bind(this.t3);
    this.t3.sendThread = async (threadId, message) => {
      await slow();
      const before = this.beforeSend;
      this.beforeSend = null;
      before?.(threadId);
      const sent = await sendThread(threadId, message);
      if (sent.ok) this.startTurn(threadId, message, this.agentReply(message));
      return sent;
    };
    const startThread = this.t3.startThread.bind(this.t3);
    this.t3.startThread = async (request) => {
      await slow();
      const started = await startThread(request);
      if (started.ok) this.startTurn(started.threadId, request.message, "first pass done");
      return started;
    };
  }

  now = (): number => this.ms;

  sleep = (ms: number): Promise<void> => new Promise((resolve) => this.at(this.ms + ms, resolve));

  at(at: number, fire: () => void): void {
    this.timers.push({ at, order: this.seq++, fire });
  }

  // `userText` is a new turn of the thread: it starts now, or when the turn in flight has ended (a busy thread takes a message as its next turn).
  startTurn(threadId: string, userText: string, reply: string | null): void {
    this.runs += 1;
    const queue = this.waitingTurns.get(threadId) ?? [];
    queue.push({ run: `run-${this.runs + 1}`, text: userText, reply });
    this.waitingTurns.set(threadId, queue);
    this.beginNextTurn(threadId);
  }

  private beginNextTurn(threadId: string): void {
    if (this.inTurn.has(threadId)) return;
    const turn = this.waitingTurns.get(threadId)?.shift();
    if (turn === undefined) return;
    this.inTurn.add(threadId);
    const said = this.transcripts.get(threadId) ?? [];
    this.transcripts.set(threadId, said);
    said.push({ role: "user", runId: turn.run, text: turn.text });
    this.t3.holdingThread(threadId, busy(turn.run, [...said]));
    this.at(this.ms + this.turnMs, () => {
      if (turn.reply !== null) said.push({ role: "assistant", runId: turn.run, text: turn.reply });
      this.t3.holdingThread(threadId, idle(turn.run, [...said], this.turnStatus));
      const next = (): void => {
        this.inTurn.delete(threadId);
        this.beginNextTurn(threadId);
      };
      if (this.turnGapMs > 0) this.at(this.ms + this.turnGapMs, next);
      else next();
    });
  }

  holdIdleThread(threadId = "thread-9", run = "run-1"): void {
    this.engine.store.set(DAY_THREAD_KEY, threadId);
    const said: ThreadMessage[] = [{ role: "user", runId: run, text: "wake: tick" }, { role: "assistant", runId: run, text: "earlier pass" }];
    this.transcripts.set(threadId, said);
    this.t3.holdingThread(threadId, idle(run, said));
  }

  operatorWrites(afterMs: number, ...updates: TelegramUpdate[]): void {
    this.at(this.ms + afterMs, () => this.telegram.holding(updates));
  }

  private fireNext(limit: number): boolean {
    const due = this.timers.filter((t) => t.at <= limit).sort((a, b) => a.at - b.at || a.order - b.order)[0];
    if (due === undefined) return false;
    this.timers = this.timers.filter((t) => t !== due);
    this.ms = Math.max(this.ms, due.at);
    due.fire();
    return true;
  }

  // Runs `work` while the virtual clock moves to each timer in turn, whenever nothing else can run.
  async drive<A>(work: Promise<A>): Promise<A> {
    let isDone = false;
    const finished = work.finally(() => { isDone = true; });
    while (!isDone) {
      await new Promise((resolve) => setImmediate(resolve));
      if (!isDone && !this.fireNext(Infinity)) throw new Error("the tick waits for nothing");
    }
    return finished;
  }

  // Lets time pass, with its timers, up to `target`.
  async passUntil(target: number): Promise<void> {
    for (;;) {
      await new Promise((resolve) => setImmediate(resolve));
      if (!this.fireNext(target)) break;
    }
    this.ms = Math.max(this.ms, target);
  }

  // A second tick on its own engine that shares this world's store, as a tick T3 starts while the first still runs.
  overlappingEngine(): ReturnType<typeof bareEngine> {
    const other = bareEngine();
    Object.defineProperty(other, "store", { value: this.engine.store });
    this.engine2 = other;
    return other;
  }

  tick(on: ReturnType<typeof bareEngine> = this.engine): Promise<RunOutcome> {
    return this.drive(this.startTick(on));
  }

  startTick(on: ReturnType<typeof bareEngine>): Promise<RunOutcome> {
    const body = createChatTick({
      engine: on.engine, schemas: SCHEMAS, policy, watch, tg, thread, host: this.host, t3cli: this.t3, telegramFor: () => this.telegram,
      configDir: CONFIG, now: this.now, sleep: this.sleep, digest: textDigest, newHolder: () => `cycle-${++this.holders}`,
    }).body;
    return on.runWorkflow("run-1", body as () => Flow<unknown>, function* () {});
  }

  // Ticks start every minute; a tick that ends early leaves the rest of the minute to the clock.
  async ticks(count: number): Promise<RunOutcome[]> {
    const outcomes: RunOutcome[] = [];
    let start = this.ms;
    for (let n = 0; n < count; n += 1) {
      await this.passUntil(start);
      this.engine.journal.length = 0;
      outcomes.push(await this.tick());
      start += 60 * SECS;
    }
    return outcomes;
  }

  stateOf(): tg.ChatState {
    return (this.engine.store.get(STATE_KEY) as tg.ChatState | undefined) ?? tg.EMPTY_CHAT_STATE;
  }

  logOf(): ReadonlyArray<tg.ChatLogEntry> {
    return (this.engine.store.get(DAY_LOG_KEY) as ReadonlyArray<tg.ChatLogEntry> | undefined) ?? [];
  }

  actions(): string[] {
    return this.logOf().map((e) => e.action);
  }
}

test("an operator message reaches the idle shift thread marked as Telegram, and the turn's reply comes back once, as a reply to it", async () => {
  const w = new World();
  w.holdIdleThread();
  w.operatorWrites(5 * SECS, operator(5, "how is T-0001?"));
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "completed");
  assert.match(String(outcome!.result), /^\d+ polls, 1 accepted, 0 dropped, 1 sent to the thread, 1 replied$/);
  assert.deepEqual(w.t3.sentToThreads, [{ threadId: "thread-9", message: "[telegram] how is T-0001?" }]);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: "answer to [telegram] how is T-0001?", replyTo: 50 }]);
  assert.deepEqual(w.stateOf(), { offset: 6, queue: [] });
  assert.equal(w.t3.startedThreads.length, 0);
  assert.equal(w.engine.store.get(DAY_THREAD_KEY), "thread-9");
});

test("the first poll of a tick waits up to 50 s from the stored offset, and no tick overlaps the next minute", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set(STATE_KEY, { offset: 31, queue: [] });
  const start = w.ms;
  await w.ticks(1);
  assert.deepEqual(w.telegram.polls[0], { offset: 31, timeoutSeconds: 50 });
  assert.ok(w.ms - start <= 50 * SECS, `the cycle took ${w.ms - start} ms`);
});

test("the chat shows typing at once and every 4 s while the message waits, and stops when the reply is sent", async () => {
  const w = new World();
  w.holdIdleThread();
  w.operatorWrites(5 * SECS, operator(5, "status?"));
  const replyAt: number[] = [];
  w.telegram.onSent = (kind) => { if (kind === "typing") w.typedAt.push(w.ms); else replyAt.push(w.ms); };
  await w.ticks(1);
  assert.ok(w.typedAt.length >= 5, `typed ${w.typedAt.length} times`);
  assert.equal(w.typedAt[0], NOON + 5 * SECS, "right after the message was accepted");
  for (let n = 1; n < w.typedAt.length; n += 1) assert.equal(w.typedAt[n]! - w.typedAt[n - 1]!, tg.TYPING_EVERY_MS, `gap ${n}`);
  assert.equal(replyAt.length, 1);
  assert.ok(w.typedAt.every((t) => t <= replyAt[0]!), "no typing after the reply");
  assert.ok(w.telegram.typedChats.every((c) => c === CHAT));
});

test("with no stored thread the day's thread is started, the message waits for its first turn and is then delivered and answered", async () => {
  const w = new World({ watcher: NIGHT_ONLY });
  w.operatorWrites(2 * SECS, operator(1, "anyone there?"));
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "completed");
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.t3.startedThreads[0]!.title, "cf-watcher: night 2026-11-29");
  assert.deepEqual(w.t3.startedThreads[0]!.model, { instanceId: "claudeAgent", model: "claude-opus-5-5" });
  assert.equal(w.engine.store.get("cf/watcher/thread/night/2026-11-29"), "thread-1");
  assert.deepEqual(w.t3.sentToThreads, [{ threadId: "thread-1", message: "[telegram] anyone there?" }]);
  assert.equal(w.telegram.sentMessages.length, 1);
  assert.equal(w.telegram.sentMessages[0]!.replyTo, 10);
});

test("a thread the server no longer knows is replaced, and the message goes to the new one", async () => {
  const w = new World();
  w.engine.store.set(DAY_THREAD_KEY, "thread-lost");
  w.operatorWrites(2 * SECS, operator(1, "hello"));
  await w.ticks(1);
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.engine.store.get(DAY_THREAD_KEY), "thread-1");
  assert.equal(w.telegram.sentMessages.length, 1);
});

test("messages that arrive while the thread is in a turn wait, and are delivered after it ends, one at a time, in order, each answered as a reply to its own message", async () => {
  const w = new World();
  w.holdIdleThread();
  w.startTurn("thread-9", "wake: tick", "earlier pass done");
  w.operatorWrites(2 * SECS, operator(1, "first"));
  w.operatorWrites(3 * SECS, operator(2, "second"));
  await w.ticks(4);
  assert.deepEqual(w.t3.sentToThreads.map((s) => s.message), ["[telegram] first", "[telegram] second"]);
  assert.deepEqual(w.telegram.sentMessages.map((m) => [m.text, m.replyTo]), [["answer to [telegram] first", 10], ["answer to [telegram] second", 20]]);
  assert.deepEqual(w.stateOf(), { offset: 3, queue: [] });
  const firstAnswered = w.actions().indexOf("replied in Telegram");
  assert.ok(w.actions().indexOf("sent to the watcher thread", firstAnswered) > firstAnswered, "the second is sent only after the first was answered");
});

test("a turn that fails sends one short error line instead of a reply", async () => {
  const w = new World();
  w.holdIdleThread();
  w.turnStatus = "failed";
  w.operatorWrites(2 * SECS, operator(1, "do it"));
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: tg.FAILED_TEXT, replyTo: 10 }]);
  assert.deepEqual(w.logOf().map((e) => e.outcome).filter((o) => o.startsWith("failed")), ["failed, run-2"]);
});

test("a turn that ends with no assistant text sends the error line", async () => {
  const w = new World();
  w.holdIdleThread();
  w.agentReply = () => null;
  w.operatorWrites(2 * SECS, operator(1, "do it"));
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages.map((m) => m.text), [tg.FAILED_TEXT]);
});

const sentItem = (over: Partial<tg.ChatItem> = {}): tg.ChatItem => ({
  updateId: 4, messageId: 40, receivedAt: new Date(NOON - 31 * 60_000).toISOString(), text: "slow one", phase: "awaiting-turn", threadId: "thread-9",
  baselineRunId: "run-1", sentAt: new Date(NOON - 31 * 60_000).toISOString(), answer: null, attempts: 0, lastError: null, ...over,
});

test("a turn that outlasts the limit sends the timed-out line, once", async () => {
  const w = new World();
  w.holdIdleThread();
  w.t3.holdingThread("thread-9", busy("run-2"));
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem()] });
  await w.ticks(2);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: tg.TIMED_OUT_TEXT, replyTo: 40 }]);
  assert.deepEqual(w.stateOf().queue, []);
});

test("a thread that vanished during the turn gets the thread-gone line", async () => {
  const w = new World();
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem({ sentAt: new Date(NOON).toISOString() })] });
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages.map((m) => m.text), [tg.GONE_TEXT]);
});

test("a message that could not be delivered within the limit is answered with the unreachable line", async () => {
  const w = new World();
  w.holdIdleThread();
  w.t3.holdingThread("thread-9", busy("run-2"));
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem({ phase: "queued", threadId: null, baselineRunId: null, sentAt: null })] });
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: tg.UNREACHABLE_TEXT, replyTo: 40 }]);
  assert.deepEqual(w.t3.sentToThreads, []);
});

test("a thread that cannot be started leaves the message queued and the tick completed", async () => {
  const w = new World({ watcher: NIGHT_ONLY });
  w.t3.exiting("Error: no such project");
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "completed");
  assert.equal(w.stateOf().queue.length, 1);
  assert.equal(w.stateOf().queue[0]!.phase, "queued");
  assert.ok(w.engine.logs.some((l) => /cannot start the thread of shift night 2026-11-29: exit 1: Error: no such project/.test(l)), w.engine.logs.join("\n"));
  assert.deepEqual(w.telegram.sentMessages, []);
});

test("a send to the thread that fails leaves the message queued for the next pass", async () => {
  const w = new World();
  w.holdIdleThread();
  w.t3.sendThread = async () => ({ ok: false, reason: "exit 1: server down" });
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  await w.ticks(1);
  assert.equal(w.stateOf().queue[0]!.phase, "queued");
  assert.ok(w.engine.logs.some((l) => /cannot send message 10 to thread thread-9: exit 1: server down/.test(l)));
});

test("a thread that cannot be read leaves the message queued and starts no second thread", async () => {
  const w = new World();
  w.holdIdleThread();
  w.t3.hanging();
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  await w.ticks(1);
  assert.equal(w.t3.startedThreads.length, 0);
  assert.equal(w.stateOf().queue.length, 1);
});

test("a message from another chat or another user is dropped and logged with its reason, no thread is touched and the offset moves", async () => {
  const w = new World();
  w.operatorWrites(2 * SECS, operator(1, "launch the missiles", { fromId: "7" }), operator(2, "me too", { chatId: "555" }));
  const [outcome] = await w.ticks(1);
  assert.match(String(outcome!.result), /0 accepted, 2 dropped/);
  assert.equal(w.t3.calls, 0);
  assert.deepEqual(w.telegram.sentMessages, []);
  assert.deepEqual(w.telegram.typedChats, []);
  assert.deepEqual(w.stateOf(), { offset: 3, queue: [] });
  assert.ok(w.engine.logs.includes("cf-tg: update 1 dropped: sender 7 is not the operator"));
  assert.ok(w.engine.logs.includes("cf-tg: update 2 dropped: chat 555 is not the configured chat"));
  assert.deepEqual(w.logOf(), []);
});

test("the shift log has the Telegram traffic with ids, thread and outcome, its source, and a digest of the text, never the text", async () => {
  const w = new World();
  w.holdIdleThread();
  w.operatorWrites(2 * SECS, operator(1, "my password is hunter2"));
  await w.ticks(1);
  assert.deepEqual(w.actions(), ["accepted", "sent to the watcher thread", "turn ended", "replied in Telegram"]);
  assert.ok(w.logOf().every((e) => e.source === "telegram"));
  assert.ok(w.logOf().every((e) => e.item === `telegram message 10 (update 1, text ${textDigest("my password is hunter2")})`));
  assert.deepEqual(w.logOf().map((e) => e.outcome), ["queued", "thread thread-9", "answered, run-2", "sent"]);
  const everything = JSON.stringify(w.logOf()) + w.engine.logs.join("\n") + w.logs.join("\n");
  assert.ok(!everything.includes("hunter2"), "the text is in no log");
});

test("a replay of the cycle after it was done neither redelivers nor loses a message", async () => {
  const w = new World();
  w.holdIdleThread();
  w.operatorWrites(2 * SECS, operator(1, "once only"));
  w.engine.crash = { at: "cycle", when: "after-effect" } satisfies CrashPoint;
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "skipped", "the replayed cycle finds the message already handled: it did nothing");
  assert.equal(outcome!.restarts, 1);
  assert.equal(w.t3.sentToThreads.length, 1);
  assert.equal(w.telegram.sentMessages.length, 1);
  assert.deepEqual(w.stateOf(), { offset: 2, queue: [] });
});

test("Telegram that repeats an update it was already confirmed is not queued twice", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set(STATE_KEY, { offset: 2, queue: [sentItem({ updateId: 1, messageId: 10, phase: "replying", answer: "x", sentAt: new Date(NOON).toISOString(), receivedAt: new Date(NOON).toISOString() })] });
  w.telegram.holding([operator(1, "again")]);
  await w.ticks(1);
  assert.equal(w.t3.sentToThreads.length, 0);
  assert.deepEqual(w.telegram.sentMessages.map((m) => m.text), ["x"]);
});

test("a reply Telegram refuses is retried and sent once; one that keeps failing is given up after the bound and logged", async () => {
  const w = new World();
  w.holdIdleThread();
  const send = w.telegram.sendMessage.bind(w.telegram);
  let refusals = 2;
  w.telegram.sendMessage = async (chatId, text, replyTo) => (refusals-- > 0 ? { ok: false, reason: "telegram sendMessage refused: status 500, no description" } : send(chatId, text, replyTo));
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  await w.ticks(1);
  assert.equal(w.telegram.sentMessages.length, 1);
  assert.ok(w.engine.logs.some((l) => /reply to message 10 failed \(attempt 1\)/.test(l)));

  const g = new World();
  g.holdIdleThread();
  g.telegram.sendMessage = async () => ({ ok: false, reason: "telegram sendMessage refused: status 500, no description" });
  g.operatorWrites(2 * SECS, operator(1, "hi"));
  await g.ticks(2);
  assert.deepEqual(g.telegram.sentMessages, []);
  assert.deepEqual(g.stateOf().queue, []);
  assert.equal(g.logOf().at(-1)?.action, "reply abandoned");
  assert.match(g.logOf().at(-1)?.outcome ?? "", /^5 attempts, last: telegram sendMessage refused/);
});

test("typing that Telegram refuses is logged and does not stop the message", async () => {
  const w = new World();
  w.holdIdleThread();
  w.telegram.sendTyping = async () => ({ ok: false, reason: "telegram sendChatAction failed: down" });
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  await w.ticks(1);
  assert.equal(w.telegram.sentMessages.length, 1);
  assert.ok(w.engine.logs.some((l) => l.startsWith("cf-tg: typing not sent: telegram sendChatAction failed")));
});

test("a poll that fails ends the tick stopped with the reason, polls on a pause and not in a hot loop, and loses nothing queued", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set(STATE_KEY, { offset: 3, queue: [] });
  w.telegram.answering({ kind: "status", status: 409 });
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "stopped");
  assert.match(outcome!.reason ?? "", /^telegram getUpdates refused: status 409.*; \d+ polls, 0 accepted/);
  assert.ok(w.telegram.polls.length <= 13, `${w.telegram.polls.length} polls`);
  assert.ok(w.telegram.polls.length > 1);
  assert.deepEqual(w.stateOf(), { offset: 3, queue: [] });
});

test("a queued message is still worked on while Telegram's poll fails", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set(STATE_KEY, { offset: 3, queue: [sentItem({ phase: "queued", receivedAt: new Date(NOON).toISOString(), threadId: null, baselineRunId: null, sentAt: null })] });
  w.telegram.answering({ kind: "status", status: 500 });
  await w.ticks(1);
  assert.equal(w.t3.sentToThreads.length, 1);
});

test("a stored state that does not fit its schema ends the tick stopped, never paused", async () => {
  const w = new World();
  const engine = w.engine.engine;
  const entry = engine.store.entry;
  engine.store.entry = ((key: string, schema: Sch<unknown>) => {
    const real = entry(key, schema);
    return key === STATE_KEY ? { ...real, get: { *[Symbol.iterator]() { yield* []; throw new Error("state does not fit its schema"); } } } : real;
  }) as typeof engine.store.entry;
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "stopped");
  assert.match(outcome!.reason ?? "", /^cf-tg cycle failed: state does not fit its schema/);
});

test("the bridge stays off with no operator user id: the tick ends skipped, naming the key, and calls neither Telegram nor T3", async () => {
  const alerts = { timezone: "Asia/Singapore", chatId: CHAT, telegramChatTokenFile: "/secrets/chat-bot", telegramTokenFile: "/secrets/alerts-bot" };
  const w = new World({ alerts });
  const [outcome] = await w.ticks(1);
  assert.deepEqual(outcome, { status: "skipped", reason: "chat bridge off: telegramOperatorId not set in alerts.json", restarts: 0 });
  assert.deepEqual(w.telegram.polls, []);
  assert.equal(w.t3.calls, 0);
});

test("the bridge needs its own bot token: cf-watch's telegramTokenFile does not count", async () => {
  const w = new World({ alerts: { chatId: CHAT, telegramTokenFile: "/secrets/alerts-bot", telegramOperatorId: OPERATOR } });
  const [outcome] = await w.ticks(1);
  assert.deepEqual(outcome, { status: "skipped", reason: "chat bridge off: telegramChatTokenFile not set in alerts.json", restarts: 0 });
});

test("a broken config ends the tick stopped with the reason and calls neither Telegram nor T3", async () => {
  const cases: ReadonlyArray<readonly [string, World, RegExp]> = [
    ["no alerts.json", new World({ alerts: null }), /^cannot read the config: cannot read .*alerts\.json/],
    ["no watcher.json", new World({ watcher: null }), /^cannot read the config: cannot read .*watcher\.json/],
    ["bad watcher.json", new World({ watcher: { instanceId: "", model: "m", shifts: [] } }), /^cannot read the config: watcher\.json: instanceId/],
    ["no repos", new World({ repo: null }), /^cannot read the config: cannot list .*repos/],
    ["no project", new World({ repo: {} }), /^cannot read the config: config\/repos\/code-factory\.json has no project/],
  ];
  for (const [name, w, reason] of cases) {
    const [outcome] = await w.ticks(1);
    assert.equal(outcome!.status, "stopped", name);
    assert.match(outcome!.reason ?? "", reason, name);
    assert.deepEqual(w.telegram.polls, [], name);
    assert.equal(w.t3.calls, 0, name);
  }
});

test("isIdle: only a report with no accepted, dropped, delivered and replied is idle", () => {
  const base = { polls: 1, accepted: 0, dropped: 0, delivered: 0, replied: 0, pollFailure: null, busyUntil: null };
  const table: ReadonlyArray<[string, Partial<CycleReport>, boolean]> = [
    ["nothing", {}, true],
    ["several polls", { polls: 5 }, true],
    ["accepted", { accepted: 1 }, false],
    ["dropped", { dropped: 1 }, false],
    ["delivered", { delivered: 1 }, false],
    ["replied", { replied: 1 }, false],
  ];
  for (const [name, patch, expected] of table) assert.equal(isIdle({ ...base, ...patch }), expected, name);
});

test("a tick with nothing to do polls, sends nothing and ends skipped with its counts", async () => {
  const w = new World();
  w.holdIdleThread();
  const [outcome] = await w.ticks(1);
  assert.deepEqual(outcome, { status: "skipped", reason: "1 polls, 0 accepted, 0 dropped, 0 sent to the thread, 0 replied", restarts: 0 });
  assert.equal(w.t3.calls, 0);
  assert.deepEqual(w.engine.stepNames(), ["cycle:step"]);
});

test("an override that hands the shift to another thread still sends the message to the shift's own thread", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set("cf/shift/watcher", { until: new Date(NOON + 3_600_000).toISOString(), holder: "thr-manual" });
  w.operatorWrites(2 * SECS, operator(1, "hi"));
  await w.ticks(1);
  assert.equal(w.t3.sentToThreads[0]?.threadId, "thread-9");
});

test("every call that can take as long as its timeout still ends the cycle before the next tick, and the message is answered over the next ticks", async () => {
  const w = new World();
  w.holdIdleThread();
  w.callMs = tg.CALL_MS;
  w.turnMs = 5 * SECS;
  w.operatorWrites(5 * SECS, operator(1, "slow world"));
  const durations: number[] = [];
  for (let n = 0; n < 6; n += 1) {
    await w.passUntil(NOON + n * 60 * SECS);
    const start = w.ms;
    w.engine.journal.length = 0;
    await w.tick();
    durations.push(w.ms - start);
  }
  assert.ok(durations.every((d) => d <= tg.HARD_MS), `cycles took ${durations.join(", ")} ms`);
  assert.equal(w.t3.sentToThreads.length, 1);
  assert.equal(w.telegram.sentMessages.length, 1, "the message is still answered once");
});

test("a cycle starts no call it could not finish by the hard deadline: late in the cycle it only polls", async () => {
  const w = new World();
  w.holdIdleThread();
  w.callMs = tg.CALL_MS;
  w.operatorWrites(tg.HARD_MS - tg.CALL_MS - 1 * SECS, operator(1, "late"));
  const start = w.ms;
  await w.tick();
  assert.ok(w.ms - start <= tg.HARD_MS, `the cycle took ${w.ms - start} ms`);
  assert.deepEqual(w.t3.sentToThreads, [], "no send to the thread was started in the last seconds");
  assert.equal(w.stateOf().queue.length, 1, "the message is queued, and the next tick delivers it");
  await w.ticks(3);
  assert.equal(w.t3.sentToThreads.length, 1);
  assert.equal(w.telegram.sentMessages.length, 1);
});

test("the cycle's bounds fit under the tick interval and the call timeouts agree", () => {
  assert.ok(tg.CYCLE_MS < tg.HARD_MS && tg.HARD_MS < 60 * SECS);
  assert.ok(tg.LEASE_MS > tg.HARD_MS, "the lease outlives a full cycle");
  assert.ok(tg.CYCLE_MS + 4 * SECS <= tg.HARD_MS, "the last long poll and its HTTP margin end inside the hard deadline");
  assert.equal(tg.CALL_MS, TELEGRAM_CALL_TIMEOUT_MS);
});

test("a cycle that finds another one's lease does nothing: no poll, no call, the tick ends stopped, and the lease is not touched", async () => {
  const w = new World();
  w.holdIdleThread();
  const until = new Date(NOON + 30 * SECS).toISOString();
  w.engine.store.set("cf/tg/lease", { holder: "someone-else", until });
  w.telegram.holding([operator(1, "hello")]);
  const [outcome] = await w.ticks(1);
  assert.deepEqual(outcome, { status: "stopped", reason: `another cf-tg cycle is running (lease until ${until})`, restarts: 0 });
  assert.deepEqual(w.telegram.polls, []);
  assert.equal(w.t3.calls, 0);
  assert.deepEqual(w.engine.store.get("cf/tg/lease"), { holder: "someone-else", until });
  assert.equal(w.engine.store.has(STATE_KEY), false);
});

test("an expired lease, even a crashed cycle's, is taken over, and the lease is given back when the cycle ends", async () => {
  const w = new World();
  w.holdIdleThread();
  w.engine.store.set("cf/tg/lease", { holder: "crashed", until: new Date(NOON - 1).toISOString() });
  const [outcome] = await w.ticks(1);
  assert.equal(outcome!.status, "skipped");
  const lease = w.engine.store.get("cf/tg/lease") as policy.Lease;
  assert.equal(lease.holder, "cycle-1");
  assert.ok(Date.parse(lease.until) <= w.ms, "released: it runs out at the end of the cycle");
  const [next] = await w.ticks(1);
  assert.equal(next!.status, "skipped", "the next tick takes it at once");
});

test("a second tick that T3 starts while the first still runs stands down: one consumer of the token, one send to the thread, one reply", async () => {
  const w = new World();
  w.holdIdleThread();
  w.operatorWrites(5 * SECS, operator(1, "once"));
  const second = w.overlappingEngine();
  const first = w.startTick(w.engine);
  const later = new Promise<RunOutcome>((resolve) => w.at(w.ms + 30 * SECS, () => resolve(w.startTick(second))));
  const [a, b] = await w.drive(Promise.all([first, later]));
  assert.equal(a.status, "completed");
  assert.deepEqual(b, { status: "stopped", reason: b.reason, restarts: 0 });
  assert.match(b.reason ?? "", /^another cf-tg cycle is running \(lease until /);
  assert.equal(w.telegram.maxConcurrentPolls, 1);
  assert.equal(w.t3.sentToThreads.length, 1);
  assert.equal(w.telegram.sentMessages.length, 1);
  assert.deepEqual(w.stateOf(), { offset: 2, queue: [] });
});

const DAY_LEASE_KEY = "cf/watcher/thread-lease/day/2026-11-29";

test("a message that finds another run starting the shift's thread waits for it, and is delivered once the lease is gone, with no second thread", async () => {
  const w = new World();
  w.engine.store.set(DAY_LEASE_KEY, { holder: "cf-watcher", until: new Date(NOON + 10 * SECS).toISOString() });
  w.operatorWrites(2 * SECS, operator(1, "anyone there?"));
  await w.ticks(3);
  assert.ok(w.engine.logs.some((l) => l.includes("cf-tg: no thread started for shift day 2026-11-29 (leased); the message waits")), w.engine.logs.join("\n"));
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.engine.store.get(DAY_THREAD_KEY), "thread-1");
  assert.deepEqual(w.t3.sentToThreads, [{ threadId: "thread-1", message: "[telegram] anyone there?" }]);
  assert.equal(w.telegram.sentMessages.length, 1);
});

// The fix of T-0227 end to end: the watcher tick and the chat cycle both see no thread for the shift, and the start takes seconds.
const watcherTick = (w: World, on: ReturnType<typeof bareEngine>): Promise<RunOutcome> => {
  const schemas: WatcherTickSchemas = { found: {}, tended: {}, override: {}, string: {}, lease: {} } as unknown as WatcherTickSchemas;
  const body = createWatcherTick({
    engine: on.engine, schemas, policy, watch, thread, host: w.host, t3cli: w.t3, configDir: CONFIG, now: () => new Date(w.ms), log: (line) => w.logs.push(line),
  }).body;
  return on.runWorkflow("watcher-1", body as () => Flow<unknown>, function* () {});
};

test("a cf-watcher tick that starts the thread while the first message arrives: one thread, the message waits for it and is answered", async () => {
  const w = new World();
  w.callMs = 3 * SECS;
  w.operatorWrites(1 * SECS, operator(1, "anyone there?"));
  const other = w.overlappingEngine();
  const [watcher, chat] = await w.drive(Promise.all([watcherTick(w, other), w.startTick(w.engine)]));
  assert.equal(watcher.status, "completed");
  assert.equal(chat.status, "completed");
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.engine.store.get(DAY_THREAD_KEY), "thread-1");
  await w.ticks(2);
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.telegram.sentMessages.length, 1);
});

test("a cf-watcher tick that comes while the first message's thread is being started stands down: one thread", async () => {
  const w = new World();
  w.callMs = 3 * SECS;
  w.telegram.holding([operator(1, "anyone there?")]);
  const other = w.overlappingEngine();
  const chat = w.startTick(w.engine);
  const watcher = new Promise<RunOutcome>((resolve) => w.at(w.ms + 4 * SECS, () => resolve(watcherTick(w, other))));
  const [chatOutcome, watcherOutcome] = await w.drive(Promise.all([chat, watcher]));
  assert.equal(chatOutcome.status, "completed");
  assert.equal(watcherOutcome.status, "stopped");
  assert.match(watcherOutcome.reason ?? "", /^cf-tg is starting the thread of shift day 2026-11-29 \(lease until /);
  assert.equal(w.t3.startedThreads.length, 1);
  assert.equal(w.engine.store.get(DAY_THREAD_KEY), "thread-1");
});

test("a wake turn that starts after the bridge looked at the thread and before its send is not mirrored as the answer, the operator's own turn is", async () => {
  const w = new World();
  w.holdIdleThread();
  w.turnGapMs = 5 * SECS;
  w.beforeSend = (threadId) => w.startTurn(threadId, "wake: tick at 2026-11-29T04:00:00.000Z", "shift pass summary");
  const shownIdle: Array<{ runId: string | null; reply: string | undefined }> = [];
  const showThread = w.t3.showThread.bind(w.t3);
  w.t3.showThread = async (threadId, count) => {
    const shown = await showThread(threadId, count);
    if (shown.ok && shown.thread.status === "completed") shownIdle.push({ runId: shown.thread.latestRunId, reply: shown.thread.messages.at(-1)?.text });
    return shown;
  };
  w.operatorWrites(2 * SECS, operator(1, "how is T-0001?"));
  await w.ticks(3);
  assert.ok(shownIdle.some((s) => s.runId === "run-2" && s.reply === "shift pass summary"), "the bridge saw the thread idle after the wake turn alone");
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: "answer to [telegram] how is T-0001?", replyTo: 10 }]);
  assert.deepEqual(w.stateOf(), { offset: 2, queue: [] });
  assert.deepEqual(w.logOf().map((e) => e.outcome), ["queued", "thread thread-9", "answered, run-3", "sent"]);
  assert.ok(w.engine.logs.includes("cf-tg: message 10: thread thread-9 turn not found yet: waiting"), "waiting while the wake turn ran");
  assert.ok(w.engine.logs.includes("cf-tg: message 10: thread thread-9 turn run-3: waiting"), "waiting while its own turn ran");
  assert.ok(w.engine.logs.includes("cf-tg: message 10: thread thread-9 turn run-3 ended: answered"));
});

test("the same text sent twice is answered twice, each time with its own turn's reply", async () => {
  const w = new World();
  w.holdIdleThread();
  let n = 0;
  w.agentReply = () => `reply ${++n}`;
  w.operatorWrites(2 * SECS, operator(1, "status?"), operator(2, "status?"));
  await w.ticks(4);
  assert.deepEqual(w.telegram.sentMessages.map((m) => [m.text, m.replyTo]), [["reply 1", 10], ["reply 2", 20]]);
});

// The operator's message (run-2, text "slow one") followed by `wakes` finished wake turns, each two messages.
const threadAfterWakes = (wakes: number): ThreadInfo => {
  const messages: ThreadMessage[] = [
    { role: "user", runId: "run-1", text: "wake: tick" }, { role: "assistant", runId: "run-1", text: "earlier pass" },
    { role: "user", runId: "run-2", text: "[telegram] slow one" }, { role: "assistant", runId: "run-2", text: "own answer" },
  ];
  for (let n = 0; n < wakes; n += 1) messages.push({ role: "user", runId: `wake-${n}`, text: "wake: tick" }, { role: "assistant", runId: `wake-${n}`, text: `summary ${n}` });
  return idle(`wake-${wakes - 1}`, messages);
};

test("the operator's message stays inside the window the bridge reads after a burst of wake turns, and is answered with its own turn's reply", async () => {
  const w = new World();
  w.t3.holdingThread("thread-9", threadAfterWakes(40));
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem({ sentAt: new Date(NOON).toISOString() })] });
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: "own answer", replyTo: 40 }]);
});

test("a burst of wake turns that pushes the operator's message out of the window is waited out and ends as timed-out, never as a wake turn's reply", async () => {
  const w = new World();
  w.t3.holdingThread("thread-9", threadAfterWakes(tg.MESSAGE_WINDOW));
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem({ sentAt: new Date(NOON).toISOString() })] });
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages, []);
  assert.equal(w.stateOf().queue[0]!.phase, "awaiting-turn");
  w.engine.store.set(STATE_KEY, { offset: 5, queue: [sentItem()] });
  await w.ticks(1);
  assert.deepEqual(w.telegram.sentMessages, [{ chatId: CHAT, text: tg.TIMED_OUT_TEXT, replyTo: 40 }]);
});
