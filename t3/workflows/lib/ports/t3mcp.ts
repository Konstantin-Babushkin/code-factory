// The thread-ending port (T-0251, L76): the one place the TS side talks to T3's local MCP endpoint. A workflow has no call
// that ends a thread, and T3 0.1.12 leaves a thread whose agent started a background task `waiting` after its run ended;
// the task's exit then starts a new turn. `t3_thread_interrupt` with `stop: true` ends the turn, its background tasks and
// its children (without `stop` a `waiting` thread answers `no_active_run`).
// The bearer token comes from T3's own MCP OAuth flow, run headless (register, a pairing code from `t3 auth pairing create`,
// decision, token), and is kept in a mode-600 file read and written here only. The token, the pairing code, the
// authorization code and the PKCE verifier never reach a result, a log line or an error text.
// The pipeline sees one of four outcomes, never an HTTP response or an MCP shape. The real adapter is tested against a local
// server that answers like T3 (t3/tests/t3mcp.test.ts) and live (`make contract.live SCENES=threads`, t3/tests/live/threads-scene.ts);
// scenarios use FakeThreadEnder (t3/tests/fakes/threads.ts). There is no shared contract suite for the fake and the real port.
import { execFile } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { chmodSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

export type ThreadEnd =
  // T3 took the request: the turn, its background tasks and its children are being ended.
  | { readonly kind: "ended" }
  // T3 had no turn to end.
  | { readonly kind: "already-idle" }
  | { readonly kind: "missing" }
  | { readonly kind: "failed"; readonly reason: string };

export interface ThreadEnderPort {
  endThread(threadId: string, reason: string): Promise<ThreadEnd>;
}

export type ThreadEnderConfig = {
  // The T3 home (`--base-dir`): its userdata/server-runtime.json says where the server listens, its secrets/ holds the token file.
  readonly baseDir?: string;
  // Tests only: the server's origin instead of the one in server-runtime.json.
  readonly serverUrl?: string;
  // The executable that makes the one-time pairing code (`t3 auth pairing create`); tests point it at a stub.
  readonly binary?: string;
  readonly now?: () => number;
  readonly timeoutMs?: number;
  readonly log?: (line: string) => void;
};

const DEFAULT_TIMEOUT_MS = 30_000;
const REDIRECT_URI = "http://127.0.0.1:9/callback";
const MCP_PROTOCOL_VERSION = "2025-06-18";
const MCP_ACCEPT = "application/json, text/event-stream";
const INTERRUPT_TOOL = "t3_thread_interrupt";
const CLIENT_NAME_PREFIX = "code-factory-";
const REMINT_BEFORE_MS = 3 * 24 * 3600 * 1000;
const TOKEN_FILE_MODE = 0o600;
const REASON_CHARS = 200;
const PAIRING_TTL = "5m";
const IS_THREAD_GONE = /is no longer available|was not found/;

export const defaultT3Home = (): string => join(homedir(), ".t3");
export const tokenFileOf = (baseDir: string): string => join(baseDir, "secrets", "cf-mcp-token.json");

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const parseJson = (text: string): unknown => {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
};

// A reply is plain JSON, or one server-sent event.
const replyJson = (text: string): unknown => {
  const data = text.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim());
  return parseJson(data.length > 0 ? data[data.length - 1]! : text.trim());
};

type StoredToken = { readonly accessToken: string; readonly expiresAt: number };

const readStored = (file: string): StoredToken | null => {
  let text: string;
  try {
    text = readFileSync(file, "utf8");
  } catch {
    return null;
  }
  const value = asRecord(parseJson(text));
  const accessToken = str(value.accessToken);
  return accessToken !== null && typeof value.expiresAt === "number" ? { accessToken, expiresAt: value.expiresAt } : null;
};

const writeStored = (file: string, stored: StoredToken): void => {
  mkdirSync(dirname(file), { recursive: true, mode: 0o700 });
  const pending = `${file}.tmp`;
  writeFileSync(pending, JSON.stringify(stored), { mode: TOKEN_FILE_MODE });
  chmodSync(pending, TOKEN_FILE_MODE);
  renameSync(pending, file);
};

const spawnPairingCode = (binary: string, baseDir: string, label: string): Promise<string> =>
  new Promise((resolve, reject) => {
    execFile(binary, ["auth", "pairing", "create", "--json", `--label=${label}`, "--ttl", PAIRING_TTL, "--base-dir", baseDir], { timeout: DEFAULT_TIMEOUT_MS }, (error, stdout) => {
      if (error) return reject(new Error(`t3 auth pairing create failed: ${error.message}`));
      const credential = str(asRecord(parseJson(stdout.trim())).credential);
      return credential === null ? reject(new Error("t3 auth pairing create printed no credential")) : resolve(credential);
    });
  });

class TokenRejected extends Error {}

type Reply = { readonly status: number; readonly headers: Headers; readonly text: string };

export const createThreadEnder = (cfg: ThreadEnderConfig = {}): ThreadEnderPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const baseDir = cfg.baseDir ?? defaultT3Home();
  const tokenFile = tokenFileOf(baseDir);
  const now = cfg.now ?? Date.now;
  const timeoutMs = cfg.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const pairingCode = (label: string): Promise<string> => spawnPairingCode(cfg.binary ?? "t3", baseDir, label);
  // One call's own state: the secrets it has seen, to cut out of a reason before it leaves (two ends may run at once).
  const forOneCall = (): ThreadEnderPort => {
    let hidden: string[] = [];
    const scrub = (text: string): string => hidden.reduce((acc, secret) => (secret === "" ? acc : acc.split(secret).join("[secret]")), text);

    const serverUrl = (): string => {
      if (cfg.serverUrl !== undefined) return cfg.serverUrl;
      const origin = str(asRecord(parseJson(readFileSync(join(baseDir, "userdata", "server-runtime.json"), "utf8"))).origin);
      if (origin === null) throw new Error("server-runtime.json has no origin: is T3 running?");
      return origin;
    };

    const post = async (url: string, path: string, body: Record<string, string> | object, headers: Record<string, string>, isForm = false): Promise<Reply> => {
      const res = await fetch(`${url}${path}`, {
        method: "POST",
        headers: { "content-type": isForm ? "application/x-www-form-urlencoded" : "application/json", ...headers },
        body: isForm ? new URLSearchParams(body as Record<string, string>).toString() : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      });
      return { status: res.status, headers: res.headers, text: await res.text() };
    };
    const okJson = (what: string, reply: Reply): Record<string, unknown> => {
      if (reply.status < 200 || reply.status >= 300) throw new Error(`${what}: T3 replied HTTP ${reply.status}`);
      return asRecord(replyJson(reply.text));
    };

    const mint = async (url: string): Promise<StoredToken> => {
      const name = `${CLIENT_NAME_PREFIX}${randomBytes(4).toString("hex")}`;
      const verifier = randomBytes(48).toString("base64url");
      hidden = [...hidden, verifier];
      const registered = okJson("oauth register", await post(url, "/oauth/mcp/register", { client_name: name, redirect_uris: [REDIRECT_URI], token_endpoint_auth_method: "none" }, {}));
      const clientId = str(registered.client_id);
      if (clientId === null) throw new Error("oauth register: no client id");
      const pairing = await pairingCode(name);
      hidden = [...hidden, pairing];
      const resource = `${url}/mcp`;
      const decided = okJson("oauth decision", await post(url, "/oauth/mcp/decision", {
        authorization: {
          response_type: "code", client_id: clientId, redirect_uri: REDIRECT_URI, code_challenge: createHash("sha256").update(verifier).digest("base64url"),
          code_challenge_method: "S256", state: randomBytes(8).toString("hex"), resource,
        },
        decision: { _tag: "pairing-code", access: "full-access", code: pairing },
      }, {}));
      const redirect = str(decided.redirectTo);
      const code = redirect === null ? null : new URL(redirect).searchParams.get("code");
      if (code === null) throw new Error("oauth decision: no authorization code in the redirect");
      hidden = [...hidden, code];
      const issued = okJson("oauth token", await post(url, "/oauth/mcp/token", {
        grant_type: "authorization_code", code, redirect_uri: REDIRECT_URI, client_id: clientId, code_verifier: verifier, resource,
      }, {}, true));
      const accessToken = str(issued.access_token);
      if (accessToken === null) throw new Error("oauth token: no access token");
      hidden = [...hidden, accessToken];
      const expiresIn = typeof issued.expires_in === "number" ? issued.expires_in : 0;
      return { accessToken, expiresAt: now() + expiresIn * 1000 };
    };

    const token = async (url: string): Promise<string> => {
      const stored = readStored(tokenFile);
      if (stored !== null && now() < stored.expiresAt - REMINT_BEFORE_MS) return stored.accessToken;
      const minted = await mint(url);
      writeStored(tokenFile, minted);
      log("t3mcp: minted a new MCP token");
      return minted.accessToken;
    };

    const rpc = (url: string, bearer: string, session: string | null, body: object): Promise<Reply> =>
      post(url, "/mcp", body, { authorization: `Bearer ${bearer}`, accept: MCP_ACCEPT, ...(session === null ? {} : { "mcp-session-id": session }) });

    const interrupt = async (url: string, bearer: string, threadId: string, reason: string): Promise<ThreadEnd> => {
      hidden = [...hidden, bearer];
      const init = await rpc(url, bearer, null, {
        jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: MCP_PROTOCOL_VERSION, capabilities: {}, clientInfo: { name: "code-factory", version: "0" } },
      });
      if (init.status === 401) throw new TokenRejected();
      if (init.status !== 200) throw new Error(`mcp initialize: T3 replied HTTP ${init.status}`);
      const session = init.headers.get("mcp-session-id");
      if (session === null) throw new Error("mcp initialize: T3 gave no session");
      const called = await rpc(url, bearer, session, {
        jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: INTERRUPT_TOOL, arguments: { threadId, stop: true, reason } },
      });
      if (called.status === 401) throw new TokenRejected();
      if (called.status !== 200) throw new Error(`mcp ${INTERRUPT_TOOL}: T3 replied HTTP ${called.status}`);
      const reply = asRecord(replyJson(called.text));
      const result = asRecord(reply.result);
      const failure = str(asRecord(reply.error).message)
        ?? (result.isError === true ? (Array.isArray(result.content) ? result.content.map((p) => str(asRecord(p).text) ?? "").join(" ") : "tool error") : null);
      if (failure !== null) return IS_THREAD_GONE.test(failure) ? { kind: "missing" } : { kind: "failed", reason: scrub(failure).slice(0, REASON_CHARS) };
      const status = str(asRecord(result.structuredContent).status);
      if (status === null) return { kind: "failed", reason: "mcp reply has no status" };
      return status === "interrupt_requested" ? { kind: "ended" } : { kind: "already-idle" };
    };

    return {
      endThread: async (threadId, reason) => {
        try {
          const url = serverUrl();
          try {
            return await interrupt(url, await token(url), threadId, reason);
          } catch (error) {
            if (!(error instanceof TokenRejected)) throw error;
            log("t3mcp: T3 refused the stored token, minting a new one");
            const minted = await mint(url);
            writeStored(tokenFile, minted);
            return await interrupt(url, minted.accessToken, threadId, reason);
          }
        } catch (error) {
          const text = error instanceof TokenRejected ? "T3 refused the MCP token" : error instanceof Error ? `${error.message} ${String(error.cause ?? "")}` : String(error);
          const failure = scrub(text).trim().slice(0, REASON_CHARS);
          log(`t3mcp: ending thread ${threadId} failed: ${failure}`);
          return { kind: "failed", reason: failure };
        }
      },
    };
  };
  return { endThread: (threadId, reason) => forOneCall().endThread(threadId, reason) };
};
