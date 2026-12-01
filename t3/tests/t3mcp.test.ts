// The thread-ending port (lib/ports/t3mcp.ts) against a local server that answers like T3 0.1.12's OAuth and /mcp endpoints
// (recorded by hand from the live probe, T-0251): the headless token flow, the token file, the interrupt and every way it fails.
import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { after, test } from "node:test";

import { createThreadEnder, defaultT3Home, tokenFileOf } from "../workflows/lib/ports/t3mcp.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

const tmp = makeTempDir("cf-t3mcp-");
after(removeTempDirs);

const TOKEN = "access-token-0123456789-abcdef";
const PAIRING = "pairing-credential-xyz-987654";

type Behavior = {
  // What the interrupt tool answers (the MCP reply body); default: the turn is being ended.
  toolReply: (threadId: string, args: Record<string, unknown>) => unknown;
  // HTTP status of `tools/call` (and of `initialize` when `rejectToken`).
  rejectToken: boolean;
  mcpStatus: number;
  isSse: boolean;
  noSession: boolean;
  registerStatus: number;
  noCode: boolean;
  noClientId: boolean;
  noAccessToken: boolean;
  expiresIn: number;
};
const ending = (threadId: string): unknown => ({ jsonrpc: "2.0", id: 2, result: { content: [{ type: "text", text: "{}" }], structuredContent: { threadId, runId: "r", status: "interrupt_requested" }, isError: false } });
const defaults = (): Behavior => ({
  toolReply: (threadId) => ending(threadId), rejectToken: false, mcpStatus: 200, isSse: false, noSession: false, registerStatus: 201, noCode: false, noClientId: false, noAccessToken: false, expiresIn: 30 * 24 * 3600,
});

type Seen = { readonly path: string; readonly body: Record<string, unknown> | string; readonly headers: IncomingMessage["headers"] };
const readBody = (req: IncomingMessage): Promise<string> =>
  new Promise((resolve) => {
    let raw = "";
    req.setEncoding("utf8").on("data", (c: string) => { raw += c; }).on("end", () => resolve(raw));
  });
const listen = (server: Server): Promise<number> => new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve((server.address() as AddressInfo).port)));
const close = (server: Server): Promise<void> => new Promise((resolve) => { server.closeAllConnections(); server.close(() => resolve()); });

type Scene = { readonly url: string; readonly seen: Seen[]; readonly behavior: Behavior; readonly stop: () => Promise<void> };
const startT3 = async (): Promise<Scene> => {
  const seen: Seen[] = [];
  const behavior = defaults();
  const server = createServer(async (req, res) => {
    const raw = await readBody(req);
    const isForm = req.headers["content-type"] === "application/x-www-form-urlencoded";
    const body = isForm ? Object.fromEntries(new URLSearchParams(raw)) : (JSON.parse(raw) as Record<string, unknown>);
    const path = req.url ?? "";
    seen.push({ path, body, headers: req.headers });
    const json = (status: number, value: unknown, headers: Record<string, string> = {}): void => {
      res.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(value));
    };
    if (path === "/oauth/mcp/register") return json(behavior.registerStatus, behavior.noClientId ? {} : { client_id: "client-1" });
    if (path === "/oauth/mcp/decision") return json(200, { redirectTo: `http://127.0.0.1:9/callback?${behavior.noCode ? "" : "code=auth-code-1&"}state=s` });
    if (path === "/oauth/mcp/token") return json(200, behavior.noAccessToken ? {} : { access_token: TOKEN, expires_in: behavior.expiresIn });
    if (path !== "/mcp") return json(404, {});
    if (behavior.rejectToken || req.headers.authorization !== `Bearer ${TOKEN}`) return json(401, {});
    if (behavior.mcpStatus !== 200) return json(behavior.mcpStatus, {});
    const rpc = body as { method: string; params: { arguments?: Record<string, unknown> } };
    if (rpc.method === "initialize") return json(200, { jsonrpc: "2.0", id: 1, result: {} }, behavior.noSession ? {} : { "mcp-session-id": "session-1" });
    const args = rpc.params.arguments ?? {};
    const reply = behavior.toolReply(String(args.threadId), args);
    if (behavior.isSse) return void res.writeHead(200, { "content-type": "text/event-stream" }).end(`event: message\ndata: ${JSON.stringify(reply)}\n\n`);
    return json(200, reply);
  });
  const port = await listen(server);
  return { url: `http://127.0.0.1:${port}`, seen, behavior, stop: () => close(server) };
};

let counter = 0;
const stubPairing = (script: string): string => {
  const dir = join(tmp, `bin-${counter++}`);
  mkdirSync(dir);
  const file = join(dir, "t3");
  writeFileSync(file, `#!/bin/sh\n${script}\n`);
  chmodSync(file, 0o755);
  return file;
};
const goodPairing = (): string => stubPairing(`echo '{"credential":"${PAIRING}","id":"p1"}'`);

type Harness = { readonly scene: Scene; readonly baseDir: string; readonly logs: string[]; readonly ender: ReturnType<typeof createThreadEnder>; readonly tokenFile: string };
const open = async (over: Partial<Parameters<typeof createThreadEnder>[0]> = {}, binary = goodPairing()): Promise<Harness> => {
  const scene = await startT3();
  const baseDir = join(tmp, `home-${counter++}`);
  mkdirSync(baseDir);
  const logs: string[] = [];
  const ender = createThreadEnder({ baseDir, serverUrl: scene.url, binary, log: (line) => logs.push(line), ...over });
  return { scene, baseDir, logs, ender, tokenFile: tokenFileOf(baseDir) };
};
const done = async (h: Harness): Promise<void> => h.scene.stop();
const registers = (h: Harness): number => h.scene.seen.filter((s) => s.path === "/oauth/mcp/register").length;

test("the first end mints a token through T3's OAuth flow, keeps it in a mode-600 file, and asks T3 to stop the thread", async () => {
  const h = await open();
  assert.deepEqual(await h.ender.endThread("thread-1", "run r ended"), { kind: "ended" });
  assert.deepEqual(h.scene.seen.map((s) => s.path), ["/oauth/mcp/register", "/oauth/mcp/decision", "/oauth/mcp/token", "/mcp", "/mcp"]);
  const decision = h.scene.seen[1]!.body as { decision: { code: string; access: string; _tag: string } };
  assert.deepEqual(decision.decision, { _tag: "pairing-code", access: "full-access", code: PAIRING });
  const call = h.scene.seen[4]!.body as { method: string; params: { name: string; arguments: object } };
  assert.equal(call.method, "tools/call");
  assert.equal(call.params.name, "t3_thread_interrupt");
  assert.deepEqual(call.params.arguments, { threadId: "thread-1", stop: true, reason: "run r ended" });
  assert.equal(h.scene.seen[4]!.headers["mcp-session-id"], "session-1");
  assert.equal(statSync(h.tokenFile).mode & 0o777, 0o600);
  assert.equal(JSON.parse(readFileSync(h.tokenFile, "utf8")).accessToken, TOKEN);
  assert.ok(h.logs.every((l) => !l.includes(TOKEN) && !l.includes(PAIRING)), h.logs.join("\n"));
  await done(h);
});

test("the PKCE challenge sent at the decision is the hash of the verifier sent at the token", async () => {
  const h = await open();
  await h.ender.endThread("t", "r");
  const { createHash } = await import("node:crypto");
  const challenge = (h.scene.seen[1]!.body as { authorization: { code_challenge: string; code_challenge_method: string } }).authorization;
  const verifier = (h.scene.seen[2]!.body as { code_verifier: string }).code_verifier;
  assert.equal(challenge.code_challenge_method, "S256");
  assert.equal(challenge.code_challenge, createHash("sha256").update(verifier).digest("base64url"));
  await done(h);
});

test("a stored token is reused: the second end registers no client", async () => {
  const h = await open();
  await h.ender.endThread("t1", "r");
  await h.ender.endThread("t2", "r");
  assert.equal(registers(h), 1);
  await done(h);
});

test("a token within three days of its end is replaced before it is used", async () => {
  const h = await open({ now: () => 1_000_000 });
  mkdirSync(join(h.baseDir, "secrets"));
  writeFileSync(h.tokenFile, JSON.stringify({ accessToken: "old-token", expiresAt: 1_000_000 + 2 * 24 * 3600 * 1000 }));
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "ended" });
  assert.equal(registers(h), 1);
  assert.equal(JSON.parse(readFileSync(h.tokenFile, "utf8")).accessToken, TOKEN);
  await done(h);
});

test("an unreadable token file is a missing token", async () => {
  const h = await open();
  mkdirSync(join(h.baseDir, "secrets"));
  for (const content of ["not json", JSON.stringify({ accessToken: "t" }), JSON.stringify({ expiresAt: 1 })]) {
    writeFileSync(h.tokenFile, content);
    assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "ended" }, content);
  }
  await done(h);
});

test("a token T3 refuses is replaced once and the end then goes through", async () => {
  const h = await open();
  mkdirSync(join(h.baseDir, "secrets"));
  writeFileSync(h.tokenFile, JSON.stringify({ accessToken: "revoked-token", expiresAt: Date.now() + 20 * 24 * 3600 * 1000 }));
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "ended" });
  assert.equal(registers(h), 1);
  assert.ok(h.logs.some((l) => l.includes("refused the stored token")));
  await done(h);
});

test("a token T3 keeps refusing is a failure, not a loop", async () => {
  const h = await open();
  h.scene.behavior.rejectToken = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "T3 refused the MCP token" });
  assert.equal(registers(h), 2);
  await done(h);
});

test("a token T3 refuses at the tool call is a failure too", async () => {
  const h = await open();
  const first = await h.ender.endThread("t", "r");
  assert.equal(first.kind, "ended");
  h.scene.behavior.toolReply = () => ending("t");
  // the server forgets the token between initialize and the call
  const realFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async (input, init) => {
    const body = typeof init?.body === "string" ? init.body : "";
    if (body.includes("tools/call") && calls++ < 2) return new Response("{}", { status: 401 });
    return realFetch(input, init);
  };
  try {
    assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "T3 refused the MCP token" });
  } finally {
    globalThis.fetch = realFetch;
  }
  await done(h);
});

test("a thread with no turn to end is already idle; any other T3 status is idle too", async () => {
  const h = await open();
  for (const status of ["no_active_run", "completed", "interrupted"]) {
    h.scene.behavior.toolReply = (threadId) => ({ jsonrpc: "2.0", id: 2, result: { structuredContent: { threadId, runId: null, status }, isError: false } });
    assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "already-idle" }, status);
  }
  await done(h);
});

test("a thread T3 does not know is missing, by the tool error or the protocol error", async () => {
  const h = await open();
  h.scene.behavior.toolReply = () => ({ jsonrpc: "2.0", id: 2, result: { content: [{ type: "text", text: "Thread x was not found." }], isError: true } });
  assert.deepEqual(await h.ender.endThread("x", "r"), { kind: "missing" });
  h.scene.behavior.toolReply = () => ({ jsonrpc: "2.0", id: 2, error: { code: -32000, message: "Thread x is no longer available." } });
  assert.deepEqual(await h.ender.endThread("x", "r"), { kind: "missing" });
  await done(h);
});

test("any other tool error is a failure whose reason never holds a secret", async () => {
  const h = await open();
  h.scene.behavior.toolReply = () => ({ jsonrpc: "2.0", id: 2, result: { content: [{ type: "text", text: `denied for ${TOKEN}` }, { type: "image" }], isError: true } });
  const ended = await h.ender.endThread("t", "r");
  assert.equal(ended.kind, "failed");
  assert.ok(ended.kind === "failed" && !ended.reason.includes(TOKEN) && ended.reason.includes("[secret]"), JSON.stringify(ended));
  h.scene.behavior.toolReply = () => ({ jsonrpc: "2.0", id: 2, result: { isError: true } });
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "tool error" });
  await done(h);
});

test("a reply without a status is a failure", async () => {
  const h = await open();
  h.scene.behavior.toolReply = () => ({ jsonrpc: "2.0", id: 2, result: { structuredContent: {}, isError: false } });
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "mcp reply has no status" });
  await done(h);
});

test("a reply sent as a server-sent event is read", async () => {
  const h = await open();
  h.scene.behavior.isSse = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "ended" });
  await done(h);
});

test("T3 answering with an error status, or no session, is a failure with the step named", async () => {
  const h = await open();
  h.scene.behavior.mcpStatus = 500;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "mcp initialize: T3 replied HTTP 500" });
  h.scene.behavior.mcpStatus = 200;
  h.scene.behavior.noSession = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "mcp initialize: T3 gave no session" });
  await done(h);
});

test("a tool call answered with an error status is a failure", async () => {
  const h = await open();
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (input, init) => {
    const body = typeof init?.body === "string" ? init.body : "";
    return body.includes("tools/call") ? new Response("{}", { status: 502 }) : realFetch(input, init);
  };
  try {
    assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "mcp t3_thread_interrupt: T3 replied HTTP 502" });
  } finally {
    globalThis.fetch = realFetch;
  }
  await done(h);
});

test("each step of the token flow that T3 refuses is named in the failure", async () => {
  const h = await open();
  h.scene.behavior.registerStatus = 500;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "oauth register: T3 replied HTTP 500" });
  h.scene.behavior.registerStatus = 201;
  h.scene.behavior.noClientId = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "oauth register: no client id" });
  h.scene.behavior.noClientId = false;
  h.scene.behavior.noCode = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "oauth decision: no authorization code in the redirect" });
  h.scene.behavior.noCode = false;
  h.scene.behavior.noAccessToken = true;
  assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "oauth token: no access token" });
  assert.ok(!existsSync(h.tokenFile));
  await done(h);
});

test("a token with no lifetime is used once and minted again next time", async () => {
  const h = await open();
  h.scene.behavior.expiresIn = 0;
  await h.ender.endThread("t1", "r");
  await h.ender.endThread("t2", "r");
  assert.equal(registers(h), 2);
  await done(h);
});

test("a pairing code that cannot be made is a failure that names the command", async () => {
  const failing = await open({}, stubPairing("echo broken >&2; exit 3"));
  const ended = await failing.ender.endThread("t", "r");
  assert.equal(ended.kind, "failed");
  assert.ok(ended.kind === "failed" && ended.reason.startsWith("t3 auth pairing create failed"), JSON.stringify(ended));
  await done(failing);
  const empty = await open({}, stubPairing("echo '{}'"));
  assert.deepEqual(await empty.ender.endThread("t", "r"), { kind: "failed", reason: "t3 auth pairing create printed no credential" });
  await done(empty);
});

test("the server is found through server-runtime.json of the T3 home; without it the end fails with a reason", async () => {
  const scene = await startT3();
  const baseDir = join(tmp, `home-${counter++}`);
  const logs: string[] = [];
  const ender = createThreadEnder({ baseDir, binary: goodPairing(), log: (l) => logs.push(l) });
  assert.equal((await ender.endThread("t", "r")).kind, "failed");
  mkdirSync(join(baseDir, "userdata"), { recursive: true });
  writeFileSync(join(baseDir, "userdata", "server-runtime.json"), JSON.stringify({ port: 1 }));
  assert.deepEqual(await ender.endThread("t", "r"), { kind: "failed", reason: "server-runtime.json has no origin: is T3 running?" });
  writeFileSync(join(baseDir, "userdata", "server-runtime.json"), JSON.stringify({ origin: scene.url }));
  assert.deepEqual(await ender.endThread("t", "r"), { kind: "ended" });
  await scene.stop();
});

test("a server that is not listening is a failure", async () => {
  const scene = await startT3();
  const url = scene.url;
  await scene.stop();
  const baseDir = join(tmp, `home-${counter++}`);
  const ender = createThreadEnder({ baseDir, serverUrl: url, binary: goodPairing(), timeoutMs: 2000, log: () => {} });
  assert.equal((await ender.endThread("t", "r")).kind, "failed");
});

test("a failure that is not an Error is still a reason", async () => {
  const h = await open();
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw "plain text";
  };
  try {
    assert.deepEqual(await h.ender.endThread("t", "r"), { kind: "failed", reason: "plain text" });
  } finally {
    globalThis.fetch = realFetch;
  }
  await done(h);
});

test("the defaults point at the user's T3 home", () => {
  assert.ok(defaultT3Home().endsWith("/.t3"));
  assert.equal(tokenFileOf("/h"), "/h/secrets/cf-mcp-token.json");
});
