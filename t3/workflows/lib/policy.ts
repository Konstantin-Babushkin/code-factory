// Pure policy for cf.ts: no T3 globals, no I/O, so `node --test` covers it (t3/tests/).
// The T3 loader caches imported modules: a change here needs a T3 server restart to take effect.

export const tail = (s: string, n = 4000): string => (s.length > n ? `…${s.slice(-n)}` : s);

export const slugify = (s: string): string =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

export const branchFor = (id: string, title: string): string => `cf/${id}-${slugify(title)}`;

export type ModelRef = { readonly instanceId: string; readonly model: string };
export const isSameModel = (a: ModelRef, b: ModelRef): boolean =>
  a.instanceId === b.instanceId && a.model === b.model;

export const fill = (tpl: string, vars: Readonly<Record<string, string>>): string =>
  tpl.replace(/\{\{(\w+)\}\}/g, (m: string, k: string) => (k in vars ? vars[k] : m));

export const bullets = (xs: ReadonlyArray<string>): string =>
  xs.length ? xs.map((x) => `- ${x}`).join("\n") : "- (none)";

// ASSUMPTION: a provider usage/rate limit surfaces in a failed agent's reason with one of these.
const LIMIT = /usage limit|rate[ -]?limit|\b429\b|overloaded|quota|too many requests/i;
export const isUsageLimit = (reason: string): boolean => LIMIT.test(reason);

export type GateMode = "human" | "auto" | "none";
// "pass" goes on without a person; "ask" puts the stage's output to one.
export const gateDecision = (
  mode: GateMode, ambiguity: number, questions: ReadonlyArray<string>, maxAmbiguity: number,
): "pass" | "ask" => {
  if (mode === "none") return "pass";
  if (mode === "human") return "ask";
  return ambiguity <= maxAmbiguity && questions.length === 0 ? "pass" : "ask";
};

// Slots: ids of runs holding one. Ended runs (not in `live`) drop out; `runId` joins if room.
export const nextRunning = (
  current: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string, maxRunning: number,
): ReadonlyArray<string> => {
  const kept = current.filter((x) => live.has(x) || x === runId);
  return kept.includes(runId) || kept.length >= maxRunning ? kept : [...kept, runId];
};

export const isReviewCapReached = (
  reviewing: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string, cap: number,
): boolean => reviewing.filter((x) => live.has(x) && x !== runId).length >= cap;

export const withoutId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  xs.filter((x) => x !== id);

export const withId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  [...withoutId(xs, id), id];

// Allocated task ids start at T-0102 (T-0101 was the first cf@1 task).
export const FIRST_ID_COUNTER = 102;
export const taskId = (n: number): string => `T-${String(n).padStart(4, "0")}`;

export type PrReview = {
  readonly state: string;
  readonly submittedAt: string;
  readonly body: string;
  readonly author?: { readonly login?: string };
};
// The newest "changes requested" review submitted after `since` (ISO time), as fix feedback.
export const changesRequestedSince = (reviews: ReadonlyArray<PrReview>, since: string): string | null => {
  const hit = reviews.filter((r) => r.state === "CHANGES_REQUESTED" && r.submittedAt > since).pop();
  return hit ? `${hit.author?.login ?? "reviewer"}: ${hit.body || "(no summary; see inline comments)"}` : null;
};

// Debt items to start: *.md under the dir, not started before (by run key), while under the cap.
export const debtToStart = (
  files: ReadonlyArray<string>, startedKeys: ReadonlySet<string>, keyOf: (f: string) => string,
  queued: number, maxQueued: number,
): ReadonlyArray<string> => {
  const fresh = files.filter((f) => f.endsWith(".md") && !startedKeys.has(keyOf(f))).sort();
  return fresh.slice(0, Math.max(0, maxQueued - queued));
};

export const debtTitle = (path: string, body: string): string =>
  (/^#\s+(.+)$/m.exec(body)?.[1] ?? path.split("/").pop()?.replace(/\.md$/, "") ?? path).slice(0, 80);

// Alerts: a paused run alerts at once; a question alerts after it has waited `staleHours`.
export const isAlertDue = (status: string, detail: string, ageHours: number, staleHours: number): boolean =>
  status === "paused" || (status === "waiting" && /gate|human-|failed/.test(detail) && ageHours >= staleHours);
