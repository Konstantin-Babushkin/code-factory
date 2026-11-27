// Registration and log decisions of live-check (t3/bin/live-check.sh, run through livecheck-cli.ts).
// Pure: no T3 globals, no I/O, no runtime import of another lib module (a static one would be served from the T3
// module cache after a change there; types are erased), so `node --test` covers it. cf.ts imports this file dynamically with its mtime in the URL.
import type { RegisteredEvent, T3LogEvent } from "./ports/t3log.ts";

// `name@version` of every `workflow("<name>", { version: <n>` in the sources, sorted, no repeats.
export const workflowVersions = (source: string): ReadonlyArray<string> => {
  const found = [...source.matchAll(/\bworkflow\(\s*"([^"]+)"\s*,\s*\{\s*version:\s*(\d+)/g)].map((m) => `${m[1]}@${m[2]}`);
  return [...new Set(found)].sort();
};

// The newest registration at or after `sinceMs`, else null. The events are the server log's (ports/t3log.ts).
export const latestRegistered = (events: ReadonlyArray<T3LogEvent>, sinceMs: number): RegisteredEvent | null =>
  events.filter((e): e is RegisteredEvent => e.kind === "registered" && e.atMs >= sinceMs).reduce<RegisteredEvent | null>(
    (newest, e) => (newest === null || e.atMs >= newest.atMs ? e : newest), null);

// From when a registration event counts after a deploy. The T3 loader reloads only when the bytes of a
// top-level workflow file change (each carries the lib stamp); the hashes cover all of them. A deploy
// that leaves them equal (bin/cf, prompts) gets no event, so 0 = the latest one stands. Unknown
// before-bytes (first deploy) count as changed.
export const registerSince = (beforeHash: string, afterHash: string, deployMs: number): number =>
  beforeHash !== "" && beforeHash === afterHash ? 0 : deployMs;

export const missingWorkflows = (expected: ReadonlyArray<string>, registered: ReadonlyArray<string>): ReadonlyArray<string> =>
  expected.filter((w) => !registered.includes(w));

// The T3 loader (0.1.12) does not fail a load when a name@version is defined twice: it registers both
// and lists the name twice, so two files that define cf-watch@1 are only visible here.
export const duplicateWorkflows = (registered: ReadonlyArray<string>): ReadonlyArray<string> =>
  [...new Set(registered.filter((w, i) => registered.indexOf(w) !== i))].sort();

// What live-check saved the last time steps 2 and 3 passed: the server registered exactly the top-level workflow
// files whose hash this is, at `atMs`, listing `workflows`. It outlives the server log's rotation.
export type RegistrationRecord = { readonly workflowsHash: string; readonly atMs: number; readonly workflows: ReadonlyArray<string> };

// The record file as read: null = no file, `unreadable` = a file that is not a record.
export type SavedRegistration =
  | { readonly state: "absent" }
  | { readonly state: "unreadable" }
  | { readonly state: "saved"; readonly record: RegistrationRecord };

export const registrationRecordText = (record: RegistrationRecord): string =>
  `${JSON.stringify({ workflows_hash: record.workflowsHash, at_ms: record.atMs, workflows: record.workflows })}\n`;

export const parseRegistrationRecord = (text: string | null): SavedRegistration => {
  if (text === null) return { state: "absent" };
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return { state: "unreadable" };
  }
  if (typeof raw !== "object" || raw === null) return { state: "unreadable" };
  const { workflows_hash: hash, at_ms: atMs, workflows } = raw as Record<string, unknown>;
  const isValid =
    typeof hash === "string" && hash !== "" && typeof atMs === "number" && Number.isFinite(atMs) &&
    Array.isArray(workflows) && workflows.every((w) => typeof w === "string");
  return isValid ? { state: "saved", record: { workflowsHash: hash, atMs, workflows: workflows as string[] } } : { state: "unreadable" };
};

export type NoRegistrationReason = "reload-expected" | "no-record" | "unreadable-record" | "other-hash";

export type RegistrationEvidence =
  | { readonly source: "event" | "record"; readonly atMs: number; readonly workflows: ReadonlyArray<string> }
  | { readonly source: "none"; readonly reason: NoRegistrationReason };

// Where step 2 gets the registration it checks. A log event always wins. Else, when no reload is expected
// (`sinceMs` 0), the saved record stands if it is for the workflow files deployed now. After a deploy that
// reloads (`sinceMs` > 0) only a newer log event counts: a record cannot say the new bytes were registered.
export const chooseRegistration = (
  event: RegisteredEvent | null, saved: SavedRegistration, currentHash: string, sinceMs: number,
): RegistrationEvidence => {
  if (event !== null) return { source: "event", atMs: event.atMs, workflows: event.workflows };
  if (sinceMs > 0) return { source: "none", reason: "reload-expected" };
  if (saved.state === "absent") return { source: "none", reason: "no-record" };
  if (saved.state === "unreadable") return { source: "none", reason: "unreadable-record" };
  if (saved.record.workflowsHash !== currentHash) return { source: "none", reason: "other-hash" };
  return { source: "record", atMs: saved.record.atMs, workflows: saved.record.workflows };
};
