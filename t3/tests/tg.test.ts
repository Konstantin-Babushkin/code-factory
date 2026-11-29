// The decisions of the cf-tg chat bridge (lib/tg.ts, policy.chatShift, watch.chatBridge*), as tables a person can read.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import type { ThreadShowResult } from "../workflows/lib/ports/t3cli.ts";
import type { TelegramUpdate } from "../workflows/lib/ports/telegram.ts";
import * as tg from "../workflows/lib/tg.ts";
import { chatBridgeRecord, chatBridgeTransition, formatChatBridgeOff } from "../workflows/lib/watch.ts";
import { textDigest } from "../workflows/lib/chat-digest.ts";

const SETTINGS: tg.ChatSettings = { tokenFile: "/secrets/chat-bot", chatId: "-1001", operatorId: "42" };
const NOW = "2026-11-29T10:00:00.000Z";
const NOW_MS = Date.parse(NOW);

const update = (updateId: number, over: { chatId?: string; fromId?: string | null; text?: string | null } = {}): TelegramUpdate => ({
  updateId, message: { messageId: updateId * 10, chatId: over.chatId ?? "-1001", fromId: over.fromId === undefined ? "42" : over.fromId, text: over.text === undefined ? `text ${updateId}` : over.text },
});

const item = (over: Partial<tg.ChatItem> = {}): tg.ChatItem => ({
  updateId: 1, messageId: 10, receivedAt: NOW, text: "approve it", phase: "queued", threadId: null, baselineRunId: null, sentAt: null, answer: null, attempts: 0, lastError: null, ...over,
});

test("the bridge needs its own bot token file, the chat id and the operator's user id; each missing key is named", () => {
  const full = { telegramChatTokenFile: "/secrets/chat-bot", chatId: "-1001", telegramOperatorId: "42" };
  assert.deepEqual(tg.chatSettings(full), { ok: true, value: SETTINGS });
  assert.deepEqual(tg.chatSettings({ ...full, telegramOperatorId: 42 }), { ok: true, value: SETTINGS });
  assert.deepEqual(tg.chatSettings({ ...full, telegramOperatorId: " 42 ", chatId: " -1001 " }), { ok: true, value: SETTINGS });
  const cases: ReadonlyArray<readonly [unknown, ReadonlyArray<string>]> = [
    [{}, ["telegramChatTokenFile", "chatId", "telegramOperatorId"]],
    [null, ["telegramChatTokenFile", "chatId", "telegramOperatorId"]],
    [{ ...full, telegramChatTokenFile: null }, ["telegramChatTokenFile"]],
    [{ ...full, telegramChatTokenFile: "  " }, ["telegramChatTokenFile"]],
    [{ ...full, chatId: null }, ["chatId"]],
    [{ ...full, telegramOperatorId: null }, ["telegramOperatorId"]],
    [{ ...full, telegramOperatorId: "abc" }, ["telegramOperatorId"]],
    [{ ...full, telegramOperatorId: -5 }, ["telegramOperatorId"]],
    [{ ...full, telegramOperatorId: 4.5 }, ["telegramOperatorId"]],
    [{ ...full, telegramOperatorId: "" }, ["telegramOperatorId"]],
    [{ telegramTokenFile: "/secrets/alerts-bot", chatId: "-1001" }, ["telegramChatTokenFile", "telegramOperatorId"]],
  ];
  for (const [raw, missing] of cases) assert.deepEqual(tg.chatSettings(raw), { ok: false, missing }, JSON.stringify(raw));
});

test("only the operator, in the configured chat, with text, is heard; everything else is dropped with its reason", () => {
  const cases: ReadonlyArray<readonly [string, TelegramUpdate, tg.Screened]> = [
    ["the operator's text", update(1), { kind: "accept", messageId: 10, text: "text 1" }],
    ["an update that is not a message", { updateId: 2, message: null }, { kind: "drop", reason: "not a message" }],
    ["another chat", update(3, { chatId: "555" }), { kind: "drop", reason: "chat 555 is not the configured chat" }],
    ["another user in the chat", update(4, { fromId: "7" }), { kind: "drop", reason: "sender 7 is not the operator" }],
    ["no sender", update(5, { fromId: null }), { kind: "drop", reason: "sender unknown is not the operator" }],
    ["no text", update(6, { text: null }), { kind: "drop", reason: "no text" }],
    ["the wrong chat wins over the wrong sender", update(7, { chatId: "555", fromId: "7" }), { kind: "drop", reason: "chat 555 is not the configured chat" }],
  ];
  for (const [name, u, want] of cases) assert.deepEqual(tg.screenUpdate(u, SETTINGS), want, name);
});

test("a batch queues the operator's messages in update order, drops the rest, and moves the offset past the highest update", () => {
  const out = tg.admit(tg.EMPTY_CHAT_STATE, [update(5), update(3, { fromId: "7" }), update(4), { updateId: 6, message: null }], SETTINGS, NOW);
  assert.deepEqual(out.accepted.map((i) => [i.updateId, i.messageId, i.phase, i.receivedAt]), [[4, 40, "queued", NOW], [5, 50, "queued", NOW]]);
  assert.deepEqual(out.dropped, [{ updateId: 3, reason: "sender 7 is not the operator" }, { updateId: 6, reason: "not a message" }]);
  assert.equal(out.state.offset, 7);
  assert.deepEqual(out.state.queue, out.accepted);
});

test("an update below the offset or already queued is not queued again, and the offset never moves back", () => {
  const queued = item({ updateId: 9 });
  const state: tg.ChatState = { offset: 8, queue: [queued] };
  const out = tg.admit(state, [update(7), update(9), update(10)], SETTINGS, NOW);
  assert.deepEqual(out.accepted.map((i) => i.updateId), [10]);
  assert.deepEqual(out.dropped, []);
  assert.equal(out.state.offset, 11);
  assert.deepEqual(out.state.queue.map((i) => i.updateId), [9, 10]);
  assert.equal(tg.admit({ offset: 20, queue: [] }, [update(3)], SETTINGS, NOW).state.offset, 20);
});

test("an empty batch keeps the state", () => {
  assert.deepEqual(tg.admit({ offset: 4, queue: [item()] }, [], SETTINGS, NOW).state, { offset: 4, queue: [item()] });
  assert.equal(tg.admit(tg.EMPTY_CHAT_STATE, [], SETTINGS, NOW).state.offset, null);
});

test("typing is due at once, and again every 4 s", () => {
  const cases: ReadonlyArray<readonly [number | null, number, boolean]> = [[null, 0, true], [1000, 4999, false], [1000, 5000, true], [1000, 9000, true], [1000, 1000, false]];
  for (const [last, now, want] of cases) assert.equal(tg.isTypingDue(last, now), want, `${last} ${now}`);
});

test("the watcher sees a Telegram message with the marker its skill keys the concise reply on", () => {
  assert.equal(tg.markedFromTelegram("how is T-0001?"), "[telegram] how is T-0001?");
});

test("a message is delivered to an idle thread, a thread is started when none lives, a busy or unreadable one is waited for, and a message that waited too long is answered with an error", () => {
  const cases: ReadonlyArray<readonly [policy.ThreadAction, number, tg.DeliveryChoice]> = [
    ["wake", 0, "deliver"], ["start", 0, "start"], ["restart", 0, "start"], ["skip-busy", 0, "wait"], ["skip-unreadable", 0, "wait"],
    ["wake", tg.DELIVERY_LIMIT_MS, "deliver"], ["wake", tg.DELIVERY_LIMIT_MS + 1, "give-up"], ["skip-busy", tg.DELIVERY_LIMIT_MS + 1, "give-up"],
  ];
  for (const [action, age, want] of cases) assert.equal(tg.deliveryChoice(action, age), want, `${action} ${age}`);
});

type Message = { readonly role: string; readonly runId: string | null; readonly text: string };
const user = (runId: string | null, text: string): Message => ({ role: "user", runId, text });
const assistant = (runId: string | null, text: string): Message => ({ role: "assistant", runId, text });
const ours = (runId: string | null = "run-3"): Message => user(runId, "[telegram] approve it");
const OLD_TURN: ReadonlyArray<Message> = [user("run-1", "wake: tick"), assistant("run-1", "nothing to do")];
const WAKE_TURN: ReadonlyArray<Message> = [user("run-2", "wake: tick"), assistant("run-2", "shift pass summary")];
const shown = (messages: ReadonlyArray<Message>, over: Partial<Extract<ThreadShowResult, { ok: true }>["thread"]> = {}): ThreadShowResult => ({
  ok: true, thread: { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId: "run-3", messages, ...over },
});
const sent = (over: Partial<tg.ChatItem> = {}): tg.ChatItem => item({ phase: "awaiting-turn", threadId: "t-1", baselineRunId: "run-1", sentAt: NOW, ...over });
const answered = (text: string, runId = "run-3"): tg.TurnVerdict => ({ kind: "reply", outcome: "answered", text, runId });
const failed = (text: string, runId: string | null = "run-3"): tg.TurnVerdict => ({ kind: "reply", outcome: "failed", text, runId });
const waiting = (runId: string | null = null): tg.TurnVerdict => ({ kind: "waiting", runId });
const LATER = NOW_MS + 1000;
const RUNNING = { status: "running", hasActiveRun: true };

test("the turn that answers a message is the one of its own user message in the thread, whatever turns started around the send", () => {
  const cases: ReadonlyArray<readonly [string, tg.ChatItem, ThreadShowResult, boolean, number, tg.TurnVerdict]> = [
    ["finished with a reply", sent(), shown([...OLD_TURN, ours(), assistant("run-3", "T-0001 is in review.")]), true, LATER, answered("T-0001 is in review.")],
    ["a wake turn started between the show and the send and ran first: its reply is not the answer", sent(),
      shown([...OLD_TURN, ...WAKE_TURN, ours(), assistant("run-3", "T-0001 is in review.")]), true, LATER, answered("T-0001 is in review.")],
    ["the wake turn ended and the operator's turn has not started: no answer yet", sent(), shown([...OLD_TURN, ...WAKE_TURN], { latestRunId: "run-2" }), true, LATER, waiting()],
    ["the operator's turn is queued behind the running wake turn", sent(), shown([...OLD_TURN, user("run-2", "wake: tick")], { latestRunId: "run-2", ...RUNNING }), false, LATER, waiting()],
    ["the operator's turn is running", sent(), shown([...OLD_TURN, ours(), assistant("run-3", "half")], RUNNING), false, LATER, waiting("run-3")],
    ["the thread says idle but its latest run is still an older one: the turn has not begun", sent(),
      shown([...OLD_TURN, ours(), assistant("run-3", "half")], { latestRunId: "run-2" }), true, LATER, waiting("run-3")],
    ["a later turn has written messages, so the operator's turn is over", sent(),
      shown([...OLD_TURN, ours(), assistant("run-3", "done"), user("run-4", "wake: tick"), assistant("run-4", "later")], { latestRunId: "run-4" }), true, LATER, answered("done")],
    ["the reply is the assistant text of the operator's turn only, the last one when there are several", sent(),
      shown([...OLD_TURN, ours(), assistant("run-3", "looking"), assistant("run-3", "done"), user("run-4", "wake: tick"), assistant("run-4", "later")], { latestRunId: "run-4" }), true, LATER, answered("done")],
    ["an identical earlier message before the baseline is not this one", sent({ baselineRunId: "run-2" }),
      shown([ours("run-1"), assistant("run-1", "old answer"), ...WAKE_TURN, ours("run-3"), assistant("run-3", "new answer")]), true, LATER, answered("new answer")],
    ["an identical earlier message and the new one not recorded yet", sent({ baselineRunId: "run-2" }),
      shown([ours("run-1"), assistant("run-1", "old answer"), ...WAKE_TURN], { latestRunId: "run-2" }), true, LATER, waiting()],
    ["a thread that never ran before", sent({ baselineRunId: null }), shown([ours("run-1"), assistant("run-1", "hi")], { latestRunId: "run-1" }), true, LATER, answered("hi", "run-1")],
    ["the text is matched without surrounding blanks", sent(), shown([...OLD_TURN, user("run-3", "[telegram] approve it \n"), assistant("run-3", "ok")]), true, LATER, answered("ok")],
    ["another message's text is not ours", sent(), shown([...OLD_TURN, user("run-3", "[telegram] something else"), assistant("run-3", "ok")]), true, LATER, waiting()],
    ["an assistant message with our text is not our user message", sent(), shown([...OLD_TURN, assistant("run-3", "[telegram] approve it")]), true, LATER, waiting()],
    ["our message without a run id cannot be attributed yet", sent(), shown([...OLD_TURN, ours(null), assistant(null, "ok")]), true, LATER, waiting()],
    ["the thread cannot be read now", sent(), { ok: false, reason: "timed out", isMissing: false }, false, LATER, waiting()],
    ["a failed turn", sent(), shown([...OLD_TURN, ours(), assistant("run-3", "partial")], { status: "failed" }), true, LATER, failed(tg.FAILED_TEXT)],
    ["an interrupted turn", sent(), shown([...OLD_TURN, ours(), assistant("run-3", "partial")], { status: "interrupted" }), true, LATER, failed(tg.FAILED_TEXT)],
    ["a finished turn with no assistant text", sent(), shown([...OLD_TURN, ours()]), true, LATER, failed(tg.FAILED_TEXT)],
    ["a finished turn whose assistant text is empty", sent(), shown([...OLD_TURN, ours(), assistant("run-3", "")]), true, LATER, failed(tg.FAILED_TEXT)],
    ["a finished turn that a later wake turn followed, with no assistant text", sent(),
      shown([...OLD_TURN, ours(), user("run-4", "wake: tick"), assistant("run-4", "later")], { latestRunId: "run-4" }), true, LATER, failed(tg.FAILED_TEXT)],
    ["the thread is gone", sent(), { ok: false, reason: "not found", isMissing: true }, false, LATER, failed(tg.GONE_TEXT, null)],
    ["a turn that never ends", sent(), shown(OLD_TURN, RUNNING), false, NOW_MS + tg.TURN_LIMIT_MS + 1, { kind: "reply", outcome: "timed-out", text: tg.TIMED_OUT_TEXT, runId: null }],
    ["at the limit it still waits", sent(), shown(OLD_TURN, RUNNING), false, NOW_MS + tg.TURN_LIMIT_MS, waiting()],
    ["an unreadable thread past the limit", sent(), { ok: false, reason: "down", isMissing: false }, false, NOW_MS + tg.TURN_LIMIT_MS + 1, { kind: "reply", outcome: "timed-out", text: tg.TIMED_OUT_TEXT, runId: null }],
    ["no send time: counted from receipt", sent({ sentAt: null }), shown(OLD_TURN, RUNNING), false, NOW_MS + tg.TURN_LIMIT_MS + 1, { kind: "reply", outcome: "timed-out", text: tg.TIMED_OUT_TEXT, runId: null }],
  ];
  for (const [name, i, thread, isIdle, now, want] of cases) assert.deepEqual(tg.turnVerdict(i, thread, isIdle, now), want, name);
});

test("a reply that Telegram refuses is tried again, with the attempt counted, until the bound; then it is given up", () => {
  let current = item({ phase: "replying", answer: "ok" });
  for (let attempt = 1; attempt < tg.MAX_REPLY_ATTEMPTS; attempt += 1) {
    const out = tg.replyFailed(current, `refused ${attempt}`);
    assert.equal(out.kind, "retry");
    if (out.kind === "retry") {
      assert.equal(out.item.attempts, attempt);
      assert.equal(out.item.lastError, `refused ${attempt}`);
      current = out.item;
    }
  }
  assert.deepEqual(tg.replyFailed(current, "refused last"), { kind: "abandon", attempts: tg.MAX_REPLY_ATTEMPTS });
});

test("the Telegram log of a shift is its own key, marks its source, names the message and carries a digest, never the text", () => {
  assert.equal(tg.chatLogKey({ name: "day", holder: "cron", date: "2026-11-29" }), "cf/watcher/log/day/2026-11-29/telegram");
  const entry = tg.chatLogEntry(NOW, item({ text: "secret words" }), textDigest("secret words"), "accepted", "queued");
  assert.deepEqual(entry, {
    at: NOW, item: `telegram message 10 (update 1, text ${textDigest("secret words")})`, action: "accepted", outcome: "queued", source: "telegram",
  });
  assert.ok(!JSON.stringify(entry).includes("secret"));
});

test("the digest tells texts apart and is not the text", () => {
  assert.notEqual(textDigest("a"), textDigest("b"));
  assert.equal(textDigest("a"), textDigest("a"));
  assert.match(textDigest("a"), /^sha256:[0-9a-f]{12}$/);
});

test("the Telegram log keeps the last entries only", () => {
  const entry = (n: number): tg.ChatLogEntry => ({ at: NOW, item: String(n), action: "a", outcome: "o", source: "telegram" });
  assert.deepEqual(tg.appendChatLog(null, entry(1)), [entry(1)]);
  const full = Array.from({ length: tg.LOG_CAP }, (_, n) => entry(n));
  const next = tg.appendChatLog(full, entry(999));
  assert.equal(next.length, tg.LOG_CAP);
  assert.equal(next[0]?.item, "1");
  assert.equal(next.at(-1)?.item, "999");
});

const SCHEDULE: policy.ShiftSchedule = { timeZone: "Asia/Singapore", shifts: [{ name: "night", from: "22:00", to: "08:00" }, { name: "day", from: "08:00", to: "22:00" }] };

test("a chat message goes to the open shift, whoever holds it", () => {
  const noon = new Date("2026-11-29T04:00:00.000Z");
  assert.deepEqual(policy.chatShift(noon, SCHEDULE, null), { name: "day", holder: "cron", date: "2026-11-29" });
  assert.deepEqual(policy.chatShift(noon, SCHEDULE, { until: null, holder: "none" }), { name: "day", holder: "none", date: "2026-11-29" });
});

test("with no open shift the day's thread is used, with the first shift of the schedule when none is named day", () => {
  const night = new Date("2026-11-28T16:00:00.000Z");
  const dayOnly: policy.ShiftSchedule = { ...SCHEDULE, shifts: [{ name: "day", from: "08:00", to: "22:00" }] };
  assert.deepEqual(policy.chatShift(night, dayOnly, null), { name: "day", holder: "cron", date: "2026-11-29" });
  const other: policy.ShiftSchedule = { ...SCHEDULE, shifts: [{ name: "work", from: "09:00", to: "17:00" }, { name: "late", from: "17:00", to: "18:00" }] };
  assert.deepEqual(policy.chatShift(night, other, null), { name: "work", holder: "cron", date: "2026-11-29" });
});

test("the bridge-off alert fires once per distinct set of missing keys, and never while the bridge can run", () => {
  assert.equal(chatBridgeRecord([]), "on");
  assert.equal(chatBridgeRecord(["chatId", "telegramOperatorId"]), "chatId,telegramOperatorId");
  assert.equal(chatBridgeTransition(null, ["telegramOperatorId"]), "off");
  assert.equal(chatBridgeTransition("telegramOperatorId", ["telegramOperatorId"]), "none");
  assert.equal(chatBridgeTransition("on", ["telegramOperatorId"]), "off");
  assert.equal(chatBridgeTransition("telegramOperatorId", ["chatId", "telegramOperatorId"]), "off");
  assert.equal(chatBridgeTransition(null, []), "none");
  assert.equal(chatBridgeTransition("telegramOperatorId", []), "none");
  assert.equal(formatChatBridgeOff(["chatId", "telegramOperatorId"]), "[TG] cf-tg chat bridge is off\nalerts.json: chatId, telegramOperatorId not set");
});
