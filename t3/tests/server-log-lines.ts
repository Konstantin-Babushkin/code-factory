// Lines of server.trace.ndjson as T3 0.1.12 writes them (the shape of the recorded fixtures in fixtures/t3/0.1.12/),
// for tests that need a log of their own: one span per line, its events carrying the pretty-printed JSON array of the log arguments.
import type { T3LogEvent } from "../workflows/lib/ports/t3log.ts";

const logArguments = (event: T3LogEvent): unknown =>
  event.kind === "registered"
    ? ["Workflows registered", { directory: "/home/factory/.t3/workflows", workflows: event.workflows }]
    : ["A workflow definitions file was not loaded", { message: event.reason, file: event.file, line: 3 }];

export const logEvent = (event: T3LogEvent): { readonly name: string; readonly timeUnixNano: string; readonly attributes: object } => ({
  name: JSON.stringify(logArguments(event), null, 2),
  timeUnixNano: `${BigInt(event.atMs) * 1_000_000n}`,
  attributes: { "effect.logLevel": "INFO" },
});

export const spanLine = (...events: ReadonlyArray<T3LogEvent>): string =>
  JSON.stringify({ type: "effect-span", name: "WorkflowRuntime.boot", events: events.map(logEvent), exit: { _tag: "Success" } });

export const registered = (iso: string, workflows: ReadonlyArray<string>): T3LogEvent =>
  ({ kind: "registered", atMs: Date.parse(iso), workflows });

export const loadFailure = (iso: string, file: string, reason: string): T3LogEvent =>
  ({ kind: "loadFailure", atMs: Date.parse(iso), file, reason });
