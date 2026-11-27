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
