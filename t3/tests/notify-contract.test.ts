import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import { createNotify, scrubToken, TELEGRAM_LIMIT } from "../workflows/lib/ports/notify.ts";
import { notifyContract, TOKEN, type Scene } from "./contract/notify.contract.ts";
import { FakeNotify, type TelegramAnswer } from "./fakes/notify.ts";

const CHAT = "4242";

notifyContract({
  name: "fake",
  open: async (answer, isConfigured): Promise<Scene> => {
    const fake = new FakeNotify(answer, isConfigured);
    return { port: fake, logs: [], requests: () => fake.requests, close: async () => {} };
  },
});

type Seen = { readonly method: string | undefined; readonly url: string | undefined; readonly body: { chat_id?: string; text?: string } };

const readBody = (req: IncomingMessage): Promise<string> =>
  new Promise((resolve) => {
    let raw = "";
    req.setEncoding("utf8").on("data", (chunk: string) => { raw += chunk; }).on("end", () => resolve(raw));
  });

const listen = (server: Server): Promise<number> =>
  new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve((server.address() as AddressInfo).port)));
const close = (server: Server): Promise<void> => new Promise((resolve) => { server.closeAllConnections(); server.close(() => resolve()); });

const tmp = mkdtempSync(join(tmpdir(), "cf-notify-"));
after(() => rmSync(tmp, { recursive: true, force: true }));
const tokenFile = (token: string): string => {
  const path = join(tmp, `token-${Math.random().toString(36).slice(2)}`);
  writeFileSync(path, `${token}\n`);
  return path;
};

type Running = { readonly baseUrl: string; readonly seen: Seen[]; readonly stop: () => Promise<void> };
const startApi = async (answer: TelegramAnswer): Promise<Running> => {
  const seen: Seen[] = [];
  const server = createServer(async (req, res) => {
    const raw = await readBody(req);
    seen.push({ method: req.method, url: req.url, body: JSON.parse(raw) as Seen["body"] });
    if (answer.kind === "status") res.writeHead(answer.status, { "content-type": "application/json" }).end(JSON.stringify({ ok: false }));
    else res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ ok: answer.kind === "ok" }));
  });
  const port = await listen(server);
  return { baseUrl: `http://127.0.0.1:${port}`, seen, stop: () => close(server) };
};

const closedPortUrl = async (): Promise<string> => {
  const server = createServer();
  const port = await listen(server);
  await close(server);
  return `http://127.0.0.1:${port}`;
};

notifyContract({
  name: "real (local http server)",
  open: async (answer, isConfigured): Promise<Scene> => {
    const logs: string[] = [];
    const api = answer.kind === "unreachable" ? null : await startApi(answer);
    const apiBaseUrl = api?.baseUrl ?? (await closedPortUrl());
    const port = createNotify({
      tokenFile: isConfigured ? tokenFile(TOKEN) : null, chatId: isConfigured ? CHAT : null, apiBaseUrl, log: (line) => logs.push(line),
    });
    return { port, logs, requests: () => api?.seen.length ?? 0, close: async () => { await api?.stop(); } };
  },
});

describe("real notify adapter: wire and secrecy", () => {
  test("posts JSON with chat_id and text to /bot<token>/sendMessage", async () => {
    const api = await startApi({ kind: "ok" });
    try {
      const port = createNotify({ tokenFile: tokenFile(TOKEN), chatId: CHAT, apiBaseUrl: api.baseUrl, log: () => {} });
      await port.send("hello");
      assert.equal(api.seen.length, 1);
      assert.equal(api.seen[0]?.method, "POST");
      assert.equal(api.seen[0]?.url, `/bot${TOKEN}/sendMessage`);
      assert.deepEqual(api.seen[0]?.body, { chat_id: CHAT, text: "hello", disable_web_page_preview: true });
    } finally {
      await api.stop();
    }
  });

  test("a text over the Telegram limit is cut to the limit", async () => {
    const api = await startApi({ kind: "ok" });
    try {
      const port = createNotify({ tokenFile: tokenFile(TOKEN), chatId: CHAT, apiBaseUrl: api.baseUrl, log: () => {} });
      await port.send("x".repeat(TELEGRAM_LIMIT + 50));
      const sent = api.seen[0]?.body.text ?? "";
      assert.equal(sent.length, TELEGRAM_LIMIT);
      assert.ok(sent.endsWith("x…"));
      await port.send("y".repeat(TELEGRAM_LIMIT));
      assert.equal(api.seen[1]?.body.text, "y".repeat(TELEGRAM_LIMIT));
    } finally {
      await api.stop();
    }
  });

  test("the token file is read at every call", async () => {
    const api = await startApi({ kind: "ok" });
    try {
      const file = tokenFile("first:token");
      const port = createNotify({ tokenFile: file, chatId: CHAT, apiBaseUrl: api.baseUrl, log: () => {} });
      await port.send("one");
      writeFileSync(file, "second:token\n");
      await port.send("two");
      assert.deepEqual(api.seen.map((s) => s.url), ["/botfirst:token/sendMessage", "/botsecond:token/sendMessage"]);
    } finally {
      await api.stop();
    }
  });

  test("a missing token file is failed, with no request", async () => {
    const api = await startApi({ kind: "ok" });
    try {
      const logs: string[] = [];
      const port = createNotify({ tokenFile: join(tmp, "absent"), chatId: CHAT, apiBaseUrl: api.baseUrl, log: (l) => logs.push(l) });
      assert.deepEqual(await port.send("hello"), { kind: "failed" });
      assert.equal(api.seen.length, 0);
      assert.equal(logs.length, 1);
    } finally {
      await api.stop();
    }
  });

  test("a server that never answers is failed once the timeout passes", async () => {
    const server = createServer(() => {});
    const port = await listen(server);
    try {
      const notify = createNotify({
        tokenFile: tokenFile(TOKEN), chatId: CHAT, apiBaseUrl: `http://127.0.0.1:${port}`, timeoutMs: 100, log: () => {},
      });
      assert.deepEqual(await notify.send("hello"), { kind: "failed" });
    } finally {
      await close(server);
    }
  });

  test("an error text that quotes the URL is logged without the token", async () => {
    const logs: string[] = [];
    const port = createNotify({ tokenFile: tokenFile(TOKEN), chatId: CHAT, apiBaseUrl: "http://bad host", log: (l) => logs.push(l) });
    assert.deepEqual(await port.send("hello"), { kind: "failed" });
    const logged = logs.join("\n");
    assert.match(logged, /^notify: send failed: /);
    assert.ok(!logged.includes(TOKEN), logged);
    assert.ok(logged.includes("[token]"), `expected the URL to be quoted and scrubbed: ${logged}`);
  });
});

test("scrubToken replaces every occurrence and leaves other text", () => {
  assert.equal(scrubToken("a SECRET b SECRET c", "SECRET"), "a [token] b [token] c");
  assert.equal(scrubToken("nothing here", ""), "nothing here");
});
