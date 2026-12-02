// One cycle of the cf-tg chat bridge (L68): about 50 s in which the operator's Telegram messages are long-polled, queued,
// handed to the watcher's shift thread one at a time, and each turn's final reply is sent back to the chat. All of it is one step
// of the tick body (lib/chat-tick.ts), so every store access and every call to Telegram or T3 sits inside a step. The state (the
// `getUpdates` offset and the queue) is one store entry, `cf/tg/state`, whose only writer is this cycle: a message is queued in
// the same write that moves the offset past it, and the cycle writes the state after every transition, so a crash costs at most the
// transition in flight. Decisions: lib/tg.ts and lib/policy.ts; the cycle only does the I/O in order.
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { T3CliPort } from "./ports/t3cli.ts";
import type { TelegramPort, TelegramUpdate } from "./ports/telegram.ts";
import type * as PolicyModule from "./policy.ts";
import type * as TgModule from "./tg.ts";
import type * as ThreadModule from "./watcher-thread.ts";
import type { ActiveShift, Lease, ShiftSchedule } from "./policy.ts";
import type { ChatItem, ChatLogEntry, ChatSettings, ChatState } from "./tg.ts";
import type { ShiftOverrideEntry } from "./watcher-tick.ts";

export type ChatConfig = {
  readonly chat: ChatSettings;
  readonly schedule: ShiftSchedule;
  readonly project: string;
  readonly model: { readonly instanceId: string; readonly model: string };
};

export type ChatCycleSchemas = {
  readonly state: Sch<ChatState>;
  readonly log: Sch<ReadonlyArray<ChatLogEntry>>;
  readonly override: Sch<ShiftOverrideEntry>;
  readonly string: Sch<string>;
  readonly lease: Sch<Lease>;
};

export type ChatCycleDeps = {
  readonly engine: Engine;
  readonly schemas: ChatCycleSchemas;
  readonly policy: typeof PolicyModule;
  readonly tg: typeof TgModule;
  readonly thread: typeof ThreadModule;
  readonly telegram: TelegramPort;
  readonly t3cli: Pick<T3CliPort, "startThread" | "showThread" | "sendThread">;
  readonly now: () => number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly digest: (text: string) => string;
  // A new id for each cycle: who holds the lease.
  readonly newHolder: () => string;
};

export type CycleReport = {
  polls: number;
  accepted: number;
  dropped: number;
  delivered: number;
  replied: number;
  // The reason of the last poll when it failed, null when the cycle's last poll was answered.
  pollFailure: string | null;
  // Set when another cycle holds the lease: this one did nothing, and says until when that one holds it.
  busyUntil: string | null;
};

export const STATE_KEY = "cf/tg/state";
export const LEASE_KEY = "cf/tg/lease";

export const runCycle = function* (deps: ChatCycleDeps, config: ChatConfig): Flow<CycleReport> {
  const { engine, policy, tg, telegram, t3cli } = deps;
  const stateEntry = engine.store.entry(STATE_KEY, deps.schemas.state);
  const overrideEntry = engine.store.entry("cf/shift/watcher", deps.schemas.override);
  const report: CycleReport = { polls: 0, accepted: 0, dropped: 0, delivered: 0, replied: 0, pollFailure: null, busyUntil: null };
  const holder = deps.newHolder();
  const leaseEntry = engine.store.entry(LEASE_KEY, deps.schemas.lease);
  const startedMs = deps.now();
  // Two cycles must never act at once (they would both write the state and poll the same token): the later one stands down.
  const lease = yield* leaseEntry.update((current) => policy.leaseAfter(current, holder, startedMs, tg.LEASE_MS));
  if (lease !== null && lease.holder !== holder) {
    report.busyUntil = lease.until;
    yield* engine.logInfo(`cf-tg: another cycle holds the lease until ${lease.until}; this one does nothing`);
    return report;
  }
  const deadline = startedMs + tg.CYCLE_MS;
  const hardDeadline = startedMs + tg.HARD_MS;
  // No call is started that could end (at its timeout) after the hard deadline.
  const hasTimeFor = (calls: number): boolean => deps.now() + calls * tg.CALL_MS <= hardDeadline;
  let state: ChatState = (yield* stateEntry.get) ?? tg.EMPTY_CHAT_STATE;
  let lastTypingMs: number | null = null;

  const nowIso = (): string => new Date(deps.now()).toISOString();

  const save = function* (next: ChatState): Flow<void> {
    state = next;
    yield* stateEntry.set(next);
  };
  const replaceHead = (head: ChatItem): ChatState => ({ ...state, queue: [head, ...state.queue.slice(1)] });
  const dropHead = (): ChatState => ({ ...state, queue: state.queue.slice(1) });

  const currentShift = function* (): Flow<ActiveShift> {
    const stored = yield* overrideEntry.get;
    const override = stored === null ? null : { until: stored.until ?? null, holder: stored.holder };
    return policy.chatShift(new Date(deps.now()), config.schedule, override);
  };

  // The Telegram traffic of the shift in its own log key; the text is never written, only its digest.
  const record = function* (item: ChatItem, action: string, outcome: string): Flow<void> {
    const log = engine.store.entry(tg.chatLogKey(yield* currentShift()), deps.schemas.log);
    const entry = tg.chatLogEntry(nowIso(), item, deps.digest(item.text), action, outcome);
    yield* log.set(tg.appendChatLog(yield* log.get, entry));
    yield* engine.logInfo(`cf-tg: ${entry.item}: ${action}: ${outcome}`);
  };

  const typing = function* (callsAfter: number): Flow<void> {
    if (!tg.isTypingDue(lastTypingMs, deps.now()) || !hasTimeFor(1 + callsAfter)) return;
    lastTypingMs = deps.now();
    const sent = yield* engine.promise(() => telegram.sendTyping(config.chat.chatId));
    if (!sent.ok) yield* engine.logInfo(`cf-tg: typing not sent: ${policy.tail(sent.reason, 200)}`);
  };

  const answerWith = function* (head: ChatItem, text: string, outcome: string): Flow<void> {
    yield* save(replaceHead({ ...head, phase: "replying", answer: text }));
    yield* record(head, "turn ended", outcome);
  };

  const deliver = function* (head: ChatItem): Flow<void> {
    const shift = yield* currentShift();
    const key = engine.store.entry(policy.watcherThreadKey(shift), deps.schemas.string);
    const stored = yield* key.get;
    const shown = stored === null ? null : yield* engine.promise(() => t3cli.showThread(stored));
    const sighting = shown === null ? "none" : deps.thread.sightingOf(policy, shown);
    const choice = tg.deliveryChoice(policy.threadAction(sighting), deps.now() - Date.parse(head.receivedAt));
    yield* engine.logInfo(`cf-tg: message ${head.messageId}: thread ${stored ?? "none"} seen ${sighting}, choice ${choice}`);
    if (choice === "give-up") return yield* answerWith(head, tg.UNREACHABLE_TEXT, "undeliverable");
    if (choice === "wait") return;
    if (choice === "start") {
      const started = yield* deps.thread.startShiftThread({ engine, policy, t3cli, schemas: deps.schemas, now: deps.now }, {
        shift, holder: "cf-tg", seen: stored, at: nowIso(), project: config.project, model: config.model,
      });
      const where = `shift ${shift.name} ${shift.date}`;
      if (started.kind === "started") return yield* engine.logInfo(`cf-tg: started thread ${started.threadId} for ${where}; the message waits for its first turn`);
      if (started.kind === "failed") return yield* engine.logInfo(`cf-tg: cannot start the thread of ${where}: ${policy.tail(started.reason, 200)}`);
      return yield* engine.logInfo(`cf-tg: no thread started for ${where} (${started.kind}); the message waits`);
    }
    const threadId = stored!;
    const sent = yield* engine.promise(() => t3cli.sendThread(threadId, tg.markedFromTelegram(head.text)));
    if (!sent.ok) return yield* engine.logInfo(`cf-tg: cannot send message ${head.messageId} to thread ${threadId}: ${policy.tail(sent.reason, 200)}`);
    const baselineRunId = shown !== null && shown.ok ? shown.thread.latestRunId : null;
    const next: ChatItem = { ...head, phase: "awaiting-turn", threadId, baselineRunId, sentAt: nowIso() };
    yield* save(replaceHead(next));
    report.delivered += 1;
    yield* record(next, "sent to the watcher thread", `thread ${threadId}`);
  };

  const collect = function* (head: ChatItem): Flow<void> {
    const threadId = head.threadId!;
    const shown = yield* engine.promise(() => t3cli.showThread(threadId, tg.MESSAGE_WINDOW));
    const verdict = tg.turnVerdict(head, shown, shown.ok && policy.isThreadIdle(shown.thread), deps.now());
    if (verdict.kind === "waiting") return yield* engine.logInfo(`cf-tg: message ${head.messageId}: thread ${threadId} turn ${verdict.runId ?? "not found yet"}: waiting`);
    const outcome = verdict.runId === null ? verdict.outcome : `${verdict.outcome}, ${verdict.runId}`;
    yield* engine.logInfo(`cf-tg: message ${head.messageId}: thread ${threadId} turn ${verdict.runId ?? "none"} ended: ${verdict.outcome}`);
    yield* answerWith(head, verdict.text, outcome);
  };

  const reply = function* (head: ChatItem): Flow<void> {
    const sent = yield* engine.promise(() => telegram.sendMessage(config.chat.chatId, head.answer!, head.messageId));
    if (sent.ok) {
      yield* save(dropHead());
      report.replied += 1;
      return yield* record(head, "replied in Telegram", "sent");
    }
    const failure = tg.replyFailed(head, sent.reason);
    if (failure.kind === "retry") {
      yield* save(replaceHead(failure.item));
      return yield* engine.logInfo(`cf-tg: reply to message ${head.messageId} failed (attempt ${failure.item.attempts}): ${policy.tail(sent.reason, 200)}`);
    }
    yield* save(dropHead());
    yield* record(head, "reply abandoned", `${failure.attempts} attempts, last: ${policy.tail(sent.reason, 200)}`);
  };

  // One transition of the head of the queue; the queue is answered in order, one message at a time.
  const advance = function* (): Flow<void> {
    const head = state.queue[0];
    if (head === undefined) return;
    const callsNeeded = head.phase === "queued" ? 2 : 1;
    yield* typing(callsNeeded);
    if (!hasTimeFor(callsNeeded)) return;
    if (head.phase === "queued") yield* deliver(head);
    else if (head.phase === "awaiting-turn") yield* collect(head);
    else yield* reply(head);
  };

  const admitUpdates = function* (updates: ReadonlyArray<TelegramUpdate>): Flow<void> {
    if (updates.length === 0) return;
    const admission = tg.admit(state, updates, config.chat, nowIso());
    yield* save(admission.state);
    report.accepted += admission.accepted.length;
    report.dropped += admission.dropped.length;
    for (const d of admission.dropped) yield* engine.logInfo(`cf-tg: update ${d.updateId} dropped: ${d.reason}`);
    for (const item of admission.accepted) yield* record(item, "accepted", "queued");
  };

  const settledWithin = (polling: Promise<unknown>, ms: number): Promise<boolean> =>
    Promise.race([polling.then(() => true), deps.sleep(ms).then(() => false)]);

  for (;;) {
    const remainingMs = deadline - deps.now();
    if (remainingMs < 1000) break;
    const polling = telegram.getUpdates(state.offset, Math.floor(remainingMs / 1000));
    report.polls += 1;
    let isPolled = false;
    while (!isPolled) {
      yield* advance();
      isPolled = yield* engine.promise(() => settledWithin(polling, tg.TYPING_EVERY_MS));
    }
    const polled = yield* engine.promise(() => polling);
    if (!polled.ok) {
      report.pollFailure = polled.reason;
      yield* engine.logInfo(`cf-tg: poll failed: ${policy.tail(polled.reason, 200)}`);
      yield* engine.promise(() => deps.sleep(tg.TYPING_EVERY_MS));
      continue;
    }
    report.pollFailure = null;
    yield* admitUpdates(polled.updates);
  }
  // A message that came in during the last seconds still gets its typing indicator and its delivery now, not a tick later.
  yield* advance();
  yield* leaseEntry.set(policy.releasedLease(holder, deps.now()));
  return report;
};
