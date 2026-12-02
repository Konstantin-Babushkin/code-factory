// The Telegram bot port of cf-tg (L68): the chat bridge's own bot, one `getUpdates` consumer per token. The token file is read
// here, at call time, and nowhere else, and only when `tokenFileRefusal` passes it; the token and the bot URL (which contains it) never reach
// a result, a log line or an error text. The port returns typed updates and `{ ok }` results, never an HTTP response or a Bot API
// object. The real adapter and the fake (t3/tests/fakes/telegram.ts) run one contract suite (t3/tests/contract/telegram.contract.ts).
import { readFileSync, statSync } from "node:fs";

import { cutText, scrubToken } from "./notify.ts";

// Ids are strings: a chat id is negative for a group, and the config holds them as text.
export type TelegramMessage = {
  readonly messageId: number;
  readonly chatId: string;
  readonly fromId: string | null;
  readonly text: string | null;
};
// `message` is null for an update that is not a new message (an edit, a join, a callback); it still moves the offset.
export type TelegramUpdate = { readonly updateId: number; readonly message: TelegramMessage | null };

export type UpdatesResult =
  | { readonly ok: true; readonly updates: ReadonlyArray<TelegramUpdate> }
  | { readonly ok: false; readonly reason: string };
export type CallResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export interface TelegramPort {
  // Long poll: answers as soon as an update past `offset` exists, or empty after `timeoutSeconds`. `offset` confirms every
  // update below it (Telegram forgets them); null confirms nothing.
  getUpdates(offset: number | null, timeoutSeconds: number): Promise<UpdatesResult>;
  // Plain text (cut to the Telegram limit), as a reply to `replyToMessageId` when given.
  sendMessage(chatId: string, text: string, replyToMessageId: number | null): Promise<CallResult>;
  sendTyping(chatId: string): Promise<CallResult>;
}

const TELEGRAM_API = "https://api.telegram.org";
// Every call is bounded so that a cf-tg cycle (lib/tg.ts CALL_MS, HARD_MS) never runs into the next tick.
export const TELEGRAM_CALL_TIMEOUT_MS = 8_000;
// A long poll holds the connection for its whole timeout; the HTTP timeout is that and a margin.
const POLL_MARGIN_MS = 4_000;

export type TelegramConfig = {
  readonly tokenFile: string;
  // Tests only: a local server standing in for the Bot API, and shorter timeouts. Never read from config or the environment.
  readonly apiBaseUrl?: string;
  readonly callTimeoutMs?: number;
  readonly pollMarginMs?: number;
  readonly log?: (line: string) => void;
};

type Wire = Record<string, unknown>;
const asWire = (v: unknown): Wire => (typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Wire) : {});
const idText = (v: unknown): string | null => (typeof v === "number" && Number.isInteger(v) ? String(v) : null);

const toUpdate = (item: unknown): TelegramUpdate | null => {
  const u = asWire(item);
  if (typeof u.update_id !== "number" || !Number.isInteger(u.update_id)) return null;
  const m = asWire(u.message);
  const chatId = idText(asWire(m.chat).id);
  if (typeof m.message_id !== "number" || chatId === null) return { updateId: u.update_id, message: null };
  const text = typeof m.text === "string" && m.text !== "" ? m.text : null;
  return { updateId: u.update_id, message: { messageId: m.message_id, chatId, fromId: idText(asWire(m.from).id), text } };
};

type Token = { readonly ok: true; readonly value: string } | { readonly ok: false; readonly reason: string };

export type TokenFileStat = { readonly mode: number; readonly uid: number };

// A token another user can read is refused before it is used: the bridge acts on the operator's word. A root-owned file no one can
// write is let through: that is a Docker secret (`/run/secrets/*`, mode 0444), and in the single-uid container 0600 would hide it from
// no process that 0444 shows it to (L71).
export const tokenFileRefusal = (file: string, stat: TokenFileStat): string | null => {
  const mode = stat.mode & 0o777;
  if ((mode & 0o077) === 0) return null;
  if (stat.uid === 0 && (mode & 0o222) === 0) return null;
  return `token file ${file} must be mode 0600 or a read-only file owned by root, it is ${mode.toString(8)}`;
};

const readToken = (file: string): Token => {
  try {
    const refusal = tokenFileRefusal(file, statSync(file));
    if (refusal !== null) return { ok: false, reason: refusal };
    const value = readFileSync(file, "utf8").trim();
    return value === "" ? { ok: false, reason: `token file ${file} is empty` } : { ok: true, value };
  } catch (error) {
    return { ok: false, reason: `cannot read token file ${file}: ${error instanceof Error ? error.message : String(error)}` };
  }
};

type Answer = { readonly ok: true; readonly result: unknown } | { readonly ok: false; readonly reason: string };

export const createTelegram = (cfg: TelegramConfig): TelegramPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const callTimeoutMs = cfg.callTimeoutMs ?? TELEGRAM_CALL_TIMEOUT_MS;

  const call = async (method: string, body: object, timeoutMs: number): Promise<Answer> => {
    const token = readToken(cfg.tokenFile);
    if (!token.ok) {
      log(`telegram: ${method}: ${token.reason}`);
      return token;
    }
    try {
      const res = await fetch(`${cfg.apiBaseUrl ?? TELEGRAM_API}/bot${token.value}/${method}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        signal: AbortSignal.timeout(timeoutMs),
        body: JSON.stringify(body),
      });
      const answer = asWire(await res.json().catch(() => null));
      if (res.status >= 200 && res.status < 300 && answer.ok === true) return { ok: true, result: answer.result };
      const description = typeof answer.description === "string" ? scrubToken(answer.description, token.value) : "no description";
      const reason = `telegram ${method} refused: status ${res.status}, ${description}`;
      log(`telegram: ${reason}`);
      return { ok: false, reason };
    } catch (error) {
      const text = error instanceof Error ? `${error.message} ${String(error.cause ?? "")}` : String(error);
      const reason = `telegram ${method} failed: ${scrubToken(text, token.value).trim()}`;
      log(`telegram: ${reason}`);
      return { ok: false, reason };
    }
  };

  return {
    getUpdates: async (offset, timeoutSeconds) => {
      const answered = await call("getUpdates", { ...(offset === null ? {} : { offset }), timeout: timeoutSeconds, allowed_updates: ["message"] },
        timeoutSeconds * 1000 + (cfg.pollMarginMs ?? POLL_MARGIN_MS));
      if (!answered.ok) return answered;
      const list = Array.isArray(answered.result) ? answered.result : [];
      return { ok: true, updates: list.flatMap((item) => toUpdate(item) ?? []) };
    },
    sendMessage: async (chatId, text, replyToMessageId) => {
      const answered = await call("sendMessage", {
        chat_id: chatId, text: cutText(text), disable_web_page_preview: true,
        ...(replyToMessageId === null ? {} : { reply_parameters: { message_id: replyToMessageId, allow_sending_without_reply: true } }),
      }, callTimeoutMs);
      return answered.ok ? { ok: true } : answered;
    },
    sendTyping: async (chatId) => {
      const answered = await call("sendChatAction", { chat_id: chatId, action: "typing" }, callTimeoutMs);
      return answered.ok ? { ok: true } : answered;
    },
  };
};
