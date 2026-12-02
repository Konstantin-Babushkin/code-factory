// The decisions of the cf-tg chat bridge (L68), pure: which Telegram updates are the operator's, what the queue of their
// messages looks like after an update batch, when the typing indicator is due, how a turn of the watcher thread ends, what is
// logged. No I/O and no node:*; the cycle that acts on them is lib/chat-cycle.ts. Policy answers it needs (is a thread idle, what to do
// with a thread) come in as arguments: a static runtime import of policy.ts would be served from the T3 module cache (see watch.ts).
import type { ThreadMessage, ThreadShowResult } from "./ports/t3cli.ts";
import type { TelegramUpdate } from "./ports/telegram.ts";
import type { ActiveShift, ThreadAction } from "./policy.ts";

export type ChatSettingKey = "telegramChatTokenFile" | "chatId" | "telegramOperatorId";
export type ChatSettings = { readonly tokenFile: string; readonly chatId: string; readonly operatorId: string };
// `missing`: the alerts.json keys that are not set (or not valid), so the bridge stays off.
export type ChatSettingsResult =
  | { readonly ok: true; readonly value: ChatSettings }
  | { readonly ok: false; readonly missing: ReadonlyArray<ChatSettingKey> };

const nonEmptyText = (v: unknown): string | null => (typeof v === "string" && v.trim() !== "" ? v.trim() : null);
const userIdText = (v: unknown): string | null =>
  typeof v === "number" && Number.isInteger(v) && v > 0 ? String(v) : typeof v === "string" && /^\d+$/.test(v.trim()) ? v.trim() : null;

// The bot token is its own key; it may name the same file as cf-watch's `telegramTokenFile` (L71): cf-watch only sends, and the
// bridge is the token's one `getUpdates` consumer. `chatId` is shared.
export const chatSettings = (raw: unknown): ChatSettingsResult => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  const tokenFile = nonEmptyText(o.telegramChatTokenFile);
  const chatId = nonEmptyText(o.chatId);
  const operatorId = userIdText(o.telegramOperatorId);
  const missing: ChatSettingKey[] = [
    ...(tokenFile === null ? (["telegramChatTokenFile"] as const) : []),
    ...(chatId === null ? (["chatId"] as const) : []),
    ...(operatorId === null ? (["telegramOperatorId"] as const) : []),
  ];
  return tokenFile === null || chatId === null || operatorId === null ? { ok: false, missing } : { ok: true, value: { tokenFile, chatId, operatorId } };
};

// One operator message on its way to the watcher and back. `queued` -> `awaiting-turn` (sent to the thread) -> `replying`
// (the answer is known and goes to the chat) -> gone from the queue.
export type ChatPhase = "queued" | "awaiting-turn" | "replying";
export type ChatItem = {
  readonly updateId: number;
  readonly messageId: number;
  readonly receivedAt: string;
  readonly text: string;
  readonly phase: ChatPhase;
  readonly threadId: string | null;
  // The thread's latest run id seen just before the message was sent. Only a lower bound: the message's own turn is found after it
  // in the thread's messages, so an earlier message with the same text (or a wake turn that started before the send) is never taken for it.
  readonly baselineRunId: string | null;
  readonly sentAt: string | null;
  readonly answer: string | null;
  readonly attempts: number;
  readonly lastError: string | null;
};
// `offset` is the next `getUpdates` offset: it moves in the same write that queues the updates it confirms, so a crash
// neither loses nor replays a message.
export type ChatState = { readonly offset: number | null; readonly queue: ReadonlyArray<ChatItem> };
export const EMPTY_CHAT_STATE: ChatState = { offset: null, queue: [] };

// A cycle must end before the next tick starts (every 60 s; ticks that overlap are not stopped by T3). It polls for CYCLE_MS at most,
// and starts no call that could end after HARD_MS. Every call it makes (Telegram, `t3`) is bounded by CALL_MS, which is the call timeout of the
// Telegram port and of the t3 CLI port in cf-tg.ts. The lease outlives a full cycle, and a cycle gives it back when it ends.
export const CYCLE_MS = 50_000;
export const HARD_MS = 56_000;
export const CALL_MS = 8_000;
export const LEASE_MS = 62_000;
export const TYPING_EVERY_MS = 4_000;
// How many of the thread's latest messages are read to find the turn of a sent message: far more than a turn or a few wake turns write.
export const MESSAGE_WINDOW = 100;
export const TURN_LIMIT_MS = 30 * 60_000;
export const DELIVERY_LIMIT_MS = 30 * 60_000;
export const MAX_REPLY_ATTEMPTS = 5;
export const LOG_CAP = 200;

export type Screened =
  | { readonly kind: "accept"; readonly messageId: number; readonly text: string }
  | { readonly kind: "drop"; readonly reason: string };

// Only the operator, in the configured chat, with text, is heard. Everything else is dropped with its reason.
export const screenUpdate = (update: TelegramUpdate, settings: ChatSettings): Screened => {
  const m = update.message;
  if (m === null) return { kind: "drop", reason: "not a message" };
  if (m.chatId !== settings.chatId) return { kind: "drop", reason: `chat ${m.chatId} is not the configured chat` };
  if (m.fromId !== settings.operatorId) return { kind: "drop", reason: `sender ${m.fromId ?? "unknown"} is not the operator` };
  if (m.text === null) return { kind: "drop", reason: "no text" };
  return { kind: "accept", messageId: m.messageId, text: m.text };
};

export type Admission = {
  readonly state: ChatState;
  readonly accepted: ReadonlyArray<ChatItem>;
  readonly dropped: ReadonlyArray<{ readonly updateId: number; readonly reason: string }>;
};

const queuedItem = (updateId: number, messageId: number, text: string, receivedAt: string): ChatItem => ({
  updateId, messageId, receivedAt, text, phase: "queued", threadId: null, baselineRunId: null, sentAt: null, answer: null, attempts: 0, lastError: null,
});

// An update below the offset or already in the queue was handled before (Telegram sends it again when a confirmation was lost).
export const admit = (state: ChatState, updates: ReadonlyArray<TelegramUpdate>, settings: ChatSettings, nowIso: string): Admission => {
  const known = (u: TelegramUpdate): boolean => (state.offset !== null && u.updateId < state.offset) || state.queue.some((i) => i.updateId === u.updateId);
  const fresh = updates.filter((u) => !known(u)).sort((a, b) => a.updateId - b.updateId);
  const accepted: ChatItem[] = [];
  const dropped: Array<{ readonly updateId: number; readonly reason: string }> = [];
  for (const u of fresh) {
    const screened = screenUpdate(u, settings);
    if (screened.kind === "accept") accepted.push(queuedItem(u.updateId, screened.messageId, screened.text, nowIso));
    else dropped.push({ updateId: u.updateId, reason: screened.reason });
  }
  const highest = updates.reduce((max, u) => Math.max(max, u.updateId), -1);
  const offset = highest < 0 ? state.offset : Math.max(state.offset ?? 0, highest + 1);
  return { state: { offset, queue: [...state.queue, ...accepted] }, accepted, dropped };
};

// While any message waits for its answer the chat shows "typing"; Telegram drops the indicator after about 5 s.
export const isTypingDue = (lastSentMs: number | null, nowMs: number): boolean => lastSentMs === null || nowMs - lastSentMs >= TYPING_EVERY_MS;

// What the watcher agent sees: the marker its skill keys the concise-reply rule on.
export const TELEGRAM_MARK = "[telegram] ";
export const markedFromTelegram = (text: string): string => `${TELEGRAM_MARK}${text}`;

export const FAILED_TEXT = "The watcher's turn failed; see its thread.";
export const TIMED_OUT_TEXT = "The watcher did not answer in time; see its thread.";
export const GONE_TEXT = "The watcher thread is gone; it restarts at the next shift tick. Send the message again.";
export const UNREACHABLE_TEXT = "Could not reach the watcher thread; try again later.";

export type DeliveryChoice = "deliver" | "start" | "wait" | "give-up";
// `action` is policy.threadAction of what was seen of the shift's thread. A message that waited longer than the limit is answered with an error line.
export const deliveryChoice = (action: ThreadAction, ageMs: number): DeliveryChoice =>
  ageMs > DELIVERY_LIMIT_MS ? "give-up"
  : action === "wake" ? "deliver"
  : action === "start" || action === "restart" ? "start"
  : "wait";

export type TurnVerdict =
  // `runId`: the turn of the message when it is found in the thread but not over yet, else null (not recorded yet, or the thread cannot be read).
  | { readonly kind: "waiting"; readonly runId: string | null }
  // `runId`: the turn that answered, null when none was found (the thread is gone, or the wait ran out).
  | { readonly kind: "reply"; readonly outcome: "answered" | "failed" | "timed-out"; readonly text: string; readonly runId: string | null };

// The turn of a sent message is the one of the first user message with its marked text after the baseline run's messages. A wake turn that
// started before the send has other text, an earlier identical message lies before the baseline.
const turnOfMessage = (item: ChatItem, messages: ReadonlyArray<ThreadMessage>): number => {
  const baselineAt = item.baselineRunId === null ? -1 : messages.findLastIndex((m) => m.runId === item.baselineRunId);
  const sentText = markedFromTelegram(item.text).trim();
  return messages.findIndex((m, at) => at > baselineAt && m.role === "user" && m.text.trim() === sentText && m.runId !== null);
};

// The turn is over when it is the thread's latest and the thread is idle, or when a later turn has written messages.
const isTurnOver = (messages: ReadonlyArray<ThreadMessage>, at: number, latestRunId: string | null): boolean =>
  latestRunId === messages[at]!.runId || messages.slice(at + 1).some((m) => m.runId !== null && m.runId !== messages[at]!.runId);

// `isIdle` is policy.isThreadIdle of the thread.
export const turnVerdict = (item: ChatItem, shown: ThreadShowResult, isIdle: boolean, nowMs: number): TurnVerdict => {
  let matchedRunId: string | null = null;
  if (shown.ok) {
    const { messages, latestRunId, status } = shown.thread;
    const at = turnOfMessage(item, messages);
    matchedRunId = at < 0 ? null : messages[at]!.runId;
    if (isIdle && at >= 0 && isTurnOver(messages, at, latestRunId)) {
      const runId = messages[at]!.runId;
      const reply = messages.findLast((m) => m.role === "assistant" && m.runId === runId && m.text !== "")?.text ?? null;
      const isFailed = latestRunId === runId && status !== "completed";
      return reply !== null && !isFailed ? { kind: "reply", outcome: "answered", text: reply, runId } : { kind: "reply", outcome: "failed", text: FAILED_TEXT, runId };
    }
  }
  if (!shown.ok && shown.isMissing) return { kind: "reply", outcome: "failed", text: GONE_TEXT, runId: null };
  return nowMs - Date.parse(item.sentAt ?? item.receivedAt) > TURN_LIMIT_MS ? { kind: "reply", outcome: "timed-out", text: TIMED_OUT_TEXT, runId: null } : { kind: "waiting", runId: matchedRunId };
};

export type ReplyFailure = { readonly kind: "retry"; readonly item: ChatItem } | { readonly kind: "abandon"; readonly attempts: number };
// A reply that Telegram does not take is tried again on the next pass, a bounded number of times, then given up (logged).
export const replyFailed = (item: ChatItem, reason: string): ReplyFailure =>
  item.attempts + 1 >= MAX_REPLY_ATTEMPTS ? { kind: "abandon", attempts: item.attempts + 1 } : { kind: "retry", item: { ...item, attempts: item.attempts + 1, lastError: reason } };

// The shift log of Telegram traffic. cf-tg is its one writer, so the watcher agent's own log array (read, append, write back) is never raced.
export type ChatLogEntry = {
  readonly at: string;
  readonly item: string;
  readonly action: string;
  readonly outcome: string;
  readonly source: "telegram";
};
export const chatLogKey = (shift: ActiveShift): string => `cf/watcher/log/${shift.name}/${shift.date}/telegram`;
// The text is never logged, only its digest: enough to tell two messages apart.
export const chatLogEntry = (at: string, item: ChatItem, digest: string, action: string, outcome: string): ChatLogEntry => ({
  at, item: `telegram message ${item.messageId} (update ${item.updateId}, text ${digest})`, action, outcome, source: "telegram",
});
export const appendChatLog = (existing: ReadonlyArray<ChatLogEntry> | null, entry: ChatLogEntry): ReadonlyArray<ChatLogEntry> =>
  [...(existing ?? []), entry].slice(-LOG_CAP);
