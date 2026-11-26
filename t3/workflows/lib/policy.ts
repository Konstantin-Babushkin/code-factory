// Pure policy for cf.ts: no T3 globals, no I/O, so `node --test` covers it (t3/tests/).
// cf.ts imports this file dynamically with its mtime in the URL, so the T3 module cache is bypassed:
// `make t3.deploy` hot-reloads a change here. It also stamps the deployed cf.ts with a hash of lib/,
// because the loader re-evaluates a workflow file only when its bytes change.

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

export type DebtPrefer = "severity" | "effort";
export type DebtLabels = { readonly severity: string | null; readonly effort: string | null; readonly filed: string | null };

const SEVERITIES = ["blocker", "must", "nice"];
const EFFORTS = ["low", "high"];
const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})/;

// Value after `label` on the first line that starts with it (case-insensitive, trimmed), else null.
const labelValue = (text: string, label: string): string | null => {
  const wanted = label.toLowerCase();
  const line = text.split("\n").map((l) => l.trim()).find((l) => l.toLowerCase().startsWith(wanted));
  return line === undefined ? null : line.slice(label.length).trim();
};

const known = (value: string | null, allowed: ReadonlyArray<string>): string | null => {
  const word = (value ?? "").split(/\s+/)[0]?.toLowerCase() ?? "";
  return allowed.includes(word) ? word : null;
};

const isoDate = (value: string | null): string | null => {
  const m = ISO_DATE.exec(value ?? "");
  if (!m) return null;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  const ok = d.getUTCFullYear() === Number(m[1]) && d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3]);
  return ok ? m[0] : null;
};

export const parseDebtItem = (text: string): DebtLabels => ({
  severity: known(labelValue(text, "Severity:"), SEVERITIES),
  effort: known(labelValue(text, "Effort:"), EFFORTS),
  filed: isoDate(labelValue(text, "Date:")),
});

const rankOf = (value: string | null, order: ReadonlyArray<string>): number =>
  value === null ? order.length : order.indexOf(value);

const debtKey = (path: string, text: string, prefer: DebtPrefer): [number, number, string, string] => {
  const item = parseDebtItem(text);
  const severity = rankOf(item.severity, SEVERITIES);
  const effort = rankOf(item.effort, EFFORTS);
  const [first, second] = prefer === "effort" ? [effort, severity] : [severity, effort];
  return [first, second, item.filed ?? "9999-99-99", path];
};

const compareKeys = (a: ReadonlyArray<number | string>, b: ReadonlyArray<number | string>): number => {
  for (let i = 0; i < a.length; i++) {
    if (a[i]! < b[i]!) return -1;
    if (a[i]! > b[i]!) return 1;
  }
  return 0;
};

// Debt items to start: *.md under the dir with a known text, not started before (by run key),
// best-ranked first (like the Python feeder), while under the cap.
export const debtToStart = (
  files: ReadonlyArray<string>, texts: ReadonlyMap<string, string>, startedKeys: ReadonlySet<string>,
  keyOf: (f: string) => string, queued: number, maxQueued: number, prefer: DebtPrefer = "severity",
): ReadonlyArray<string> => {
  const fresh = files
    .filter((f) => f.endsWith(".md") && texts.has(f) && !startedKeys.has(keyOf(f)))
    .map((f) => ({ f, key: debtKey(f, texts.get(f) ?? "", prefer) }))
    .sort((a, b) => compareKeys(a.key, b.key))
    .map((x) => x.f);
  return fresh.slice(0, Math.max(0, maxQueued - queued));
};

export const debtTitle = (path: string, body: string): string =>
  (/^#\s+(.+)$/m.exec(body)?.[1] ?? path.split("/").pop()?.replace(/\.md$/, "") ?? path).slice(0, 80);

// Alerts: a paused run alerts at once; a question alerts after it has waited `staleHours`.
export const isAlertDue = (status: string, detail: string, ageHours: number, staleHours: number): boolean =>
  status === "paused" || (status === "waiting" && /gate|human-|failed/.test(detail) && ageHours >= staleHours);
