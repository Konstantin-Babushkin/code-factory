// The notify port (cf-ports task 8, L59): Telegram delivery. The token file is read here, at call time, and
// nowhere else; the token and the bot URL (which contains it) never reach a result, a log line or an error text.
// The pipeline sees one of four outcomes, never an HTTP response. The real adapter and the fake
// (t3/tests/fakes/notify.ts) run one contract suite (t3/tests/contract/notify.contract.ts).
import { readFileSync } from "node:fs";

export type NotifyResult =
  | { readonly kind: "sent" }
  // Nothing configured to send to: the alert is only logged by the caller.
  | { readonly kind: "logged" }
  // Telegram answered and did not accept the message (a non-2xx status, or 200 with ok: false).
  | { readonly kind: "rejected"; readonly status: number }
  // No answer: connection error, timeout, unreadable token file.
  | { readonly kind: "failed" };

export interface NotifyPort {
  send(text: string): Promise<NotifyResult>;
}

export const TELEGRAM_LIMIT = 4096;
const TELEGRAM_API = "https://api.telegram.org";
const SEND_TIMEOUT_MS = 20_000;
const REDACTED = "[token]";

export type NotifyConfig = {
  readonly tokenFile: string | null;
  readonly chatId: string | null;
  // Tests only: a local server standing in for the Bot API. Never read from config or the environment.
  readonly apiBaseUrl?: string;
  readonly timeoutMs?: number;
  readonly log?: (line: string) => void;
};

export const cutText = (text: string): string =>
  text.length > TELEGRAM_LIMIT ? `${text.slice(0, TELEGRAM_LIMIT - 1)}…` : text;

// An error text can quote the request URL, and the URL carries the token.
export const scrubToken = (text: string, token: string): string =>
  token === "" ? text : text.split(token).join(REDACTED);

const isAccepted = (status: number, body: { readonly ok?: unknown } | null): boolean =>
  status >= 200 && status < 300 && body?.ok === true;

export const createNotify = (cfg: NotifyConfig): NotifyPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  return {
    send: async (text) => {
      if (!cfg.tokenFile || !cfg.chatId) return { kind: "logged" };
      let token = "";
      try {
        token = readFileSync(cfg.tokenFile, "utf8").trim();
        const res = await fetch(`${cfg.apiBaseUrl ?? TELEGRAM_API}/bot${token}/sendMessage`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          signal: AbortSignal.timeout(cfg.timeoutMs ?? SEND_TIMEOUT_MS),
          body: JSON.stringify({ chat_id: cfg.chatId, text: cutText(text), disable_web_page_preview: true }),
        });
        const body = (await res.json().catch(() => null)) as { ok?: unknown } | null;
        if (isAccepted(res.status, body)) return { kind: "sent" };
        log(`notify: telegram rejected the message, status ${res.status}`);
        return { kind: "rejected", status: res.status };
      } catch (error) {
        const reason = error instanceof Error ? `${error.message} ${String(error.cause ?? "")}` : String(error);
        log(`notify: send failed: ${scrubToken(reason, token).trim()}`);
        return { kind: "failed" };
      }
    },
  };
};
