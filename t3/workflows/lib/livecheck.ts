// Registration and log decisions of live-check (t3/bin/live-check.sh, run through livecheck-cli.ts).
// Pure: no T3 globals, no I/O, no runtime import of another lib module (a static one would be served from the T3
// module cache after a change there), so `node --test` covers it. cf.ts imports this file dynamically with its mtime in the URL.

const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const strings = (v: unknown): ReadonlyArray<string> => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

// `name@version` of every `workflow("<name>", { version: <n>` in the sources, sorted, no repeats.
export const workflowVersions = (source: string): ReadonlyArray<string> => {
  const found = [...source.matchAll(/\bworkflow\(\s*"([^"]+)"\s*,\s*\{\s*version:\s*(\d+)/g)].map((m) => `${m[1]}@${m[2]}`);
  return [...new Set(found)].sort();
};

export type Registered = { readonly atMs: number; readonly workflows: ReadonlyArray<string> };
// T3 0.1.12 logs `Workflows registered` ({directory, workflows: ["cf@2", ...]}) on every (re)load, as a span
// event of server.trace.ndjson; the event name is the pretty-printed JSON array of the log arguments.
export const parseRegistered = (ndjson: string): ReadonlyArray<Registered> => {
  const out: Registered[] = [];
  for (const line of ndjson.split("\n")) {
    if (!line.includes("Workflows registered")) continue;
    let events: unknown;
    try {
      events = asRecord(JSON.parse(line)).events;
    } catch {
      continue;
    }
    for (const ev of Array.isArray(events) ? events : []) {
      const e = asRecord(ev);
      if (typeof e.name !== "string") continue;
      try {
        const args: unknown = JSON.parse(e.name);
        const [msg, detail] = Array.isArray(args) ? args : [];
        if (msg !== "Workflows registered") continue;
        out.push({ atMs: Number(e.timeUnixNano) / 1e6, workflows: strings(asRecord(detail).workflows) });
      } catch {
        continue;
      }
    }
  }
  return out.sort((a, b) => a.atMs - b.atMs);
};

// The newest registration at or after `sinceMs`, else null.
export const latestRegistered = (events: ReadonlyArray<Registered>, sinceMs: number): Registered | null =>
  events.filter((e) => e.atMs >= sinceMs).pop() ?? null;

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
