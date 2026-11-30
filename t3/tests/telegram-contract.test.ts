import assert from "node:assert/strict";
import { chmodSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import { TELEGRAM_LIMIT } from "../workflows/lib/ports/notify.ts";
import { createTelegram, tokenFileRefusal, type TelegramPort, type TelegramUpdate } from "../workflows/lib/ports/telegram.ts";
import { telegramContract, TOKEN, type TelegramAnswer, type TelegramScene } from "./contract/telegram.contract.ts";
import { FakeTelegram } from "./fakes/telegram.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

telegramContract({ name: "fake", open: async () => new FakeTelegram() });

type Seen = { readonly method: string | undefined; readonly url: string | undefined; readonly body: Record<string, unknown> };

const readBody = (req: IncomingMessage): Promise<string> =>
  new Promise((resolve) => {
    let raw = "";
    req.setEncoding("utf8").on("data", (chunk: string) => { raw += chunk; }).on("end", () => resolve(raw));
  });
const listen = (server: Server): Promise<number> =>
  new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve((server.address() as AddressInfo).port)));
const close = (server: Server): Promise<void> => new Promise((resolve) => { server.closeAllConnections(); server.close(() => resolve()); });

const tmp = makeTempDir("cf-telegram-");
after(removeTempDirs);
const tokenFile = (token: string, mode = 0o600): string => {
  const path = join(tmp, `token-${Math.random().toString(36).slice(2)}`);
  writeFileSync(path, `${token}\n`);
  chmodSync(path, mode);
  return path;
};

const wireOf = (u: TelegramUpdate): Record<string, unknown> => {
  if (u.message === null) return { update_id: u.updateId, edited_message: { message_id: 1 } };
  const m = u.message;
  return {
    update_id: u.updateId,
    message: { message_id: m.messageId, chat: { id: Number(m.chatId) }, ...(m.fromId === null ? {} : { from: { id: Number(m.fromId) } }), ...(m.text === null ? {} : { text: m.text }) },
  };
};

class StubApi {
  readonly seen: Seen[] = [];
  // The calls Telegram took (a refused call is in `seen` only).
  readonly taken: Seen[] = [];
  held: TelegramUpdate[] = [];
  answer: TelegramAnswer = { kind: "ok" };
  private readonly server: Server;
  baseUrl = "";

  constructor() {
    this.server = createServer(async (req, res) => {
      const body = JSON.parse(await readBody(req)) as Record<string, unknown>;
      this.seen.push({ method: req.method, url: req.url, body });
      const answer = this.answer;
      if (answer.kind === "ok") this.taken.push({ method: req.method, url: req.url, body });
      if (answer.kind === "status") return void res.writeHead(answer.status, { "content-type": "application/json" }).end(JSON.stringify({ ok: false, description: `Conflict: ${TOKEN}` }));
      if (answer.kind === "not-ok") return void res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ ok: false }));
      if (req.url?.endsWith("/getUpdates") === true) {
        const offset = typeof body.offset === "number" ? body.offset : null;
        if (offset !== null) this.held = this.held.filter((u) => u.updateId >= offset);
        return void res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ ok: true, result: this.held.map(wireOf) }));
      }
      res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ ok: true, result: true }));
    });
  }

  async start(): Promise<void> {
    this.baseUrl = `http://127.0.0.1:${await listen(this.server)}`;
  }

  stop(): Promise<void> {
    return close(this.server);
  }

  calls(method: string): Seen[] {
    return this.taken.filter((s) => s.url === `/bot${TOKEN}/${method}`);
  }
}

const closedPortUrl = async (): Promise<string> => {
  const server = createServer();
  const port = await listen(server);
  await close(server);
  return `http://127.0.0.1:${port}`;
};

telegramContract({
  name: "real (local http server)",
  open: async (): Promise<TelegramScene> => {
    const api = new StubApi();
    await api.start();
    const logs: string[] = [];
    const file = tokenFile(TOKEN);
    const deadUrl = await closedPortUrl();
    let port: TelegramPort = createTelegram({ tokenFile: file, apiBaseUrl: api.baseUrl, log: (line) => logs.push(line) });
    return {
      get port() { return port; },
      logs,
      holding: (updates) => { api.held = [...api.held, ...updates]; },
      answering: (answer) => {
        api.answer = answer;
        if (answer.kind === "unreachable") port = createTelegram({ tokenFile: file, apiBaseUrl: deadUrl, log: (line) => logs.push(line) });
      },
      requests: () => api.seen.length,
      sent: () => api.calls("sendMessage").map((s) => ({ chatId: String(s.body.chat_id), text: String(s.body.text), replyTo: (s.body.reply_parameters as { message_id: number } | undefined)?.message_id ?? null })),
      typed: () => api.calls("sendChatAction").map((s) => String(s.body.chat_id)),
      close: () => api.stop(),
    };
  },
});

describe("real telegram adapter: wire and secrecy", () => {
  const withApi = async (body: (api: StubApi, make: (file: string, over?: { log?: (l: string) => void }) => TelegramPort) => Promise<void>): Promise<void> => {
    const api = new StubApi();
    await api.start();
    try {
      await body(api, (file, over) => createTelegram({ tokenFile: file, apiBaseUrl: api.baseUrl, log: over?.log ?? (() => {}) }));
    } finally {
      await api.stop();
    }
  };

  test("a poll posts the offset, the timeout and only message updates to /bot<token>/getUpdates", async () => {
    await withApi(async (api, make) => {
      await make(tokenFile(TOKEN)).getUpdates(12, 50);
      assert.equal(api.seen[0]?.method, "POST");
      assert.equal(api.seen[0]?.url, `/bot${TOKEN}/getUpdates`);
      assert.deepEqual(api.seen[0]?.body, { offset: 12, timeout: 50, allowed_updates: ["message"] });
    });
  });

  test("a poll with no offset sends none", async () => {
    await withApi(async (api, make) => {
      await make(tokenFile(TOKEN)).getUpdates(null, 5);
      assert.deepEqual(api.seen[0]?.body, { timeout: 5, allowed_updates: ["message"] });
    });
  });

  test("a reply posts the chat, the text and the message to reply to, and typing posts the typing action", async () => {
    await withApi(async (api, make) => {
      const port = make(tokenFile(TOKEN));
      await port.sendMessage("-1001", "done", 70);
      await port.sendTyping("-1001");
      assert.deepEqual(api.seen[0]?.body, { chat_id: "-1001", text: "done", disable_web_page_preview: true, reply_parameters: { message_id: 70, allow_sending_without_reply: true } });
      assert.equal(api.seen[1]?.url, `/bot${TOKEN}/sendChatAction`);
      assert.deepEqual(api.seen[1]?.body, { chat_id: "-1001", action: "typing" });
    });
  });

  test("a text over the Telegram limit is cut to the limit", async () => {
    await withApi(async (api, make) => {
      await make(tokenFile(TOKEN)).sendMessage("-1001", "x".repeat(TELEGRAM_LIMIT + 50), null);
      const sent = String(api.seen[0]?.body.text);
      assert.equal(sent.length, TELEGRAM_LIMIT);
      assert.ok(sent.endsWith("x…"));
    });
  });

  test("a message without a sender has a null sender id", async () => {
    await withApi(async (api, make) => {
      api.held = [{ updateId: 1, message: { messageId: 2, chatId: "-1001", fromId: null, text: "hi" } }];
      const polled = await make(tokenFile(TOKEN)).getUpdates(null, 1);
      assert.deepEqual(polled, { ok: true, updates: [{ updateId: 1, message: { messageId: 2, chatId: "-1001", fromId: null, text: "hi" } }] });
    });
  });

  test("the token file is read at every call", async () => {
    await withApi(async (api, make) => {
      const file = tokenFile("first:token");
      const port = make(file);
      await port.sendTyping("1");
      writeFileSync(file, "second:token\n");
      await port.sendTyping("1");
      assert.deepEqual(api.seen.map((s) => s.url), ["/botfirst:token/sendChatAction", "/botsecond:token/sendChatAction"]);
    });
  });

  for (const mode of [0o644, 0o640, 0o604, 0o660]) {
    test(`a token file of mode ${mode.toString(8)} is refused with no request, and its path and mode are logged without the token`, async () => {
      await withApi(async (api, make) => {
        const logs: string[] = [];
        const port = make(tokenFile(TOKEN, mode), { log: (l) => logs.push(l) });
        const result = await port.getUpdates(null, 1);
        assert.ok(!result.ok && /must be mode 0600 or a read-only file owned by root, it is /.test(result.reason), JSON.stringify(result));
        assert.equal(api.seen.length, 0);
        assert.ok(!logs.join("\n").includes(TOKEN));
        assert.equal(logs.length, 1);
      });
    });
  }

  const ROOT = 0;
  const FACTORY = 1000;
  for (const [mode, uid, isAccepted, why] of [
    [0o600, FACTORY, true, "the owner alone can read it"],
    [0o400, FACTORY, true, "the owner alone can read it"],
    [0o444, ROOT, true, "a Docker secret: root's, and no one can write it"],
    [0o400, ROOT, true, "root's, read-only"],
    [0o444, FACTORY, false, "others can read a user's file"],
    [0o644, ROOT, false, "root can write it"],
    [0o664, ROOT, false, "its group can write it"],
    [0o666, ROOT, false, "anyone can write it"],
  ] as const) {
    test(`tokenFileRefusal: mode ${mode.toString(8)} uid ${uid} is ${isAccepted ? "accepted" : "refused"} (${why})`, () => {
      const refusal = tokenFileRefusal("/t", { mode: 0o100000 | mode, uid });
      assert.equal(refusal === null, isAccepted, String(refusal));
    });
  }

  test("a missing or empty token file fails with no request", async () => {
    await withApi(async (api, make) => {
      const missing = await make(join(tmp, "absent")).sendTyping("1");
      assert.ok(!missing.ok && /cannot read token file/.test(missing.reason));
      const empty = join(tmp, "empty-token");
      writeFileSync(empty, "\n");
      chmodSync(empty, 0o600);
      const blank = await make(empty).sendTyping("1");
      assert.ok(!blank.ok && /is empty/.test(blank.reason));
      assert.equal(api.seen.length, 0);
    });
  });

  test("a refusal says its status and Telegram's description, with the token scrubbed from it", async () => {
    await withApi(async (api, make) => {
      api.answer = { kind: "status", status: 409 };
      const result = await make(tokenFile(TOKEN)).getUpdates(null, 1);
      assert.ok(!result.ok);
      assert.match(result.reason, /^telegram getUpdates refused: status 409, Conflict: \[token\]$/);
    });
  });

  test("a server that never answers fails a call at its timeout, and a poll at its timeout and margin, with a reason and no token", async () => {
    const server = createServer(() => {});
    const port = await listen(server);
    try {
      const adapter = createTelegram({
        tokenFile: tokenFile(TOKEN), apiBaseUrl: `http://127.0.0.1:${port}`, callTimeoutMs: 100, pollMarginMs: 100, log: () => {},
      });
      const started = Date.now();
      const results = [await adapter.sendTyping("1"), await adapter.sendMessage("1", "x", null), await adapter.getUpdates(null, 0)];
      for (const r of results) assert.ok(!r.ok && /^telegram \w+ failed: /.test(r.reason) && !r.reason.includes(TOKEN), JSON.stringify(r));
      assert.ok(Date.now() - started < 5000, "each call gave up at its own timeout");
    } finally {
      await close(server);
    }
  });
});
