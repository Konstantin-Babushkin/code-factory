// The T3 server log port (cf-ports task 7, L59): the rotated `server.trace.ndjson*` files under the T3 user data dir,
// read here and nowhere else, as typed events. The vendor format (T3 0.1.12: a span event whose name is the
// pretty-printed JSON array of the log arguments) stops in this file; the decisions on the events (the newest
// registration, load failures since a time, ...) are pure and live in livecheck.ts and watch.ts. The real adapter and
// the fake (t3/tests/fakes/t3log.ts) run one contract suite (t3/tests/contract/t3log.contract.ts); the recorded log lines
// of the pinned T3 are replayed in t3/tests/t3log.test.ts.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

// `Workflows registered` ({directory, workflows: ["cf@8", ...]}), logged on every (re)load of the workflow files.
export type RegisteredEvent = { readonly kind: "registered"; readonly atMs: number; readonly workflows: ReadonlyArray<string> };
// `A workflow definitions file was not loaded` ({message, file, line?}); `reason` is the first line of the message, whole.
export type LoadFailureEvent = { readonly kind: "loadFailure"; readonly atMs: number; readonly file: string; readonly reason: string };
export type T3LogEvent = RegisteredEvent | LoadFailureEvent;

export type T3LogQuery = {
  // A file not modified since this instant (ms), less MTIME_SLACK_MS, cannot hold a newer event and is not read. Events are not filtered.
  readonly modifiedSinceMs: number;
};

export interface T3LogPort {
  // Every event of every rotated file read, oldest first.
  events(query: T3LogQuery): ReadonlyArray<T3LogEvent>;
}

export const T3_LOG_DIR = join(homedir(), ".t3", "userdata", "logs");
// A file's modification time is coarse (a few ms behind the clock that stamped its last line) and can be set by a copy.
const MTIME_SLACK_MS = 2000;
const LOG_FILE_PREFIX = "server.trace.ndjson";
const REGISTERED_MESSAGE = "Workflows registered";
const LOAD_FAILURE_MARKER = "definitions file was not loaded";

const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const strings = (v: unknown): ReadonlyArray<string> => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const text = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);

// The log stamps events in nanoseconds since the epoch, as a decimal string (too large for a double); null when
// the stamp is anything else.
const stampMs = (nanos: unknown): number | null => (typeof nanos === "string" && /^\d+$/.test(nanos) ? Number(BigInt(nanos) / 1_000_000n) : null);

const toEvent = (logEvent: unknown): T3LogEvent | null => {
  const e = asRecord(logEvent);
  const atMs = stampMs(e.timeUnixNano);
  if (typeof e.name !== "string" || atMs === null) return null;
  let args: unknown;
  try {
    args = JSON.parse(e.name);
  } catch {
    return null;
  }
  const [message, detail] = Array.isArray(args) ? args : [];
  if (message === REGISTERED_MESSAGE) return { kind: "registered", atMs, workflows: strings(asRecord(detail).workflows) };
  if (typeof message !== "string" || !message.includes(LOAD_FAILURE_MARKER)) return null;
  const d = asRecord(detail);
  return { kind: "loadFailure", atMs, file: text(d.file) ?? "(unknown file)", reason: (text(d.message) ?? "").split("\n")[0] ?? "" };
};

// One log line is one span; its events are the log lines of that span.
const eventsOfLine = (line: string): ReadonlyArray<T3LogEvent> => {
  if (!line.includes(REGISTERED_MESSAGE) && !line.includes(LOAD_FAILURE_MARKER)) return [];
  let span: unknown;
  try {
    span = JSON.parse(line);
  } catch {
    return [];
  }
  const events = asRecord(span).events;
  return (Array.isArray(events) ? events : []).flatMap((e) => toEvent(e) ?? []);
};

export const parseLogEvents = (ndjson: string): ReadonlyArray<T3LogEvent> => ndjson.split("\n").flatMap(eventsOfLine);

export type T3LogConfig = { readonly dir: string; readonly log?: (line: string) => void };

const mtimeMs = (path: string): number => {
  try {
    return statSync(path).mtimeMs;
  } catch {
    return 0;
  }
};

const readText = (path: string): string => {
  try {
    return readFileSync(path, "utf8");
  } catch {
    return "";
  }
};

export const createT3Log = (cfg: T3LogConfig): T3LogPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const logFiles = (): string[] => {
    try {
      return readdirSync(cfg.dir).filter((f) => f.startsWith(LOG_FILE_PREFIX)).sort();
    } catch {
      log(`t3log: cannot list ${cfg.dir}; no events`);
      return [];
    }
  };
  return {
    events: ({ modifiedSinceMs }) =>
      logFiles()
        .map((f) => join(cfg.dir, f))
        .filter((path) => mtimeMs(path) >= modifiedSinceMs - MTIME_SLACK_MS)
        .flatMap((path) => parseLogEvents(readText(path)))
        .sort((a, b) => a.atMs - b.atMs),
  };
};
