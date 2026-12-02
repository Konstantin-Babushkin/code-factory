// Debt ranking of cf-debt: which unstarted docs/tech_debt items to start, best-ranked first.
// Pure: no T3 globals, no I/O, no runtime import of another lib module (a static one would be served from the T3
// module cache after a change there), so `node --test` covers it. cf.ts imports this file dynamically with its mtime in the URL.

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

export type DebtRun = {
  readonly id: string;
  readonly key?: string | null;
  readonly status?: string;
  readonly tags?: ReadonlyArray<string>;
};

export type DebtRunState = {
  readonly queued: number;
  readonly inReview: number;
  readonly startedKeys: ReadonlySet<string>;
};

// What the cf runs say about a repo's debt: how many fed runs are in work, how many live ones wait at the PR review gate
// (they hold no slot, wipReviewCap bounds them: L78, so they do not count as queued), and every run key (started items never restart).
export const debtRunState = (
  runs: ReadonlyArray<DebtRun>, liveIds: ReadonlySet<string>, repo: string, reviewingIds: ReadonlySet<string> = new Set(),
): DebtRunState => {
  const live = runs.filter((r) => liveIds.has(r.id) && r.key?.startsWith(`cf/${repo}/debt/`));
  const inReview = live.filter((r) => reviewingIds.has(r.id)).length;
  return { queued: live.length - inReview, inReview, startedKeys: new Set(runs.map((r) => r.key ?? "")) };
};

export const debtFeedLine = (repo: string, queued: number, inReview: number, maxQueued: number): string =>
  `debt feed: ${repo}: queued ${queued} (review ${inReview} not counted), maxQueued ${maxQueued}`;

export type StalledDebt = { readonly path: string; readonly status: string; readonly task: string | null };

// Items still listed whose run has ended (stopped, cancelled, failed, or completed with the file left in place): never restarted,
// reported instead. A run key is unique per item, so the first run with it is the item's run.
export const debtStalled = (
  runs: ReadonlyArray<DebtRun>, liveIds: ReadonlySet<string>, files: ReadonlyArray<string>, keyOf: (f: string) => string,
): ReadonlyArray<StalledDebt> =>
  files.flatMap((path) => {
    const run = runs.find((r) => r.key === keyOf(path));
    if (run === undefined || liveIds.has(run.id)) return [];
    return [{ path, status: run.status ?? "unknown", task: run.tags?.find((t) => /^T-\d+$/.test(t)) ?? null }];
  });

export const debtReportLines = (
  repo: string, started: ReadonlyArray<string>, stalled: ReadonlyArray<StalledDebt>,
): ReadonlyArray<string> => [
  ...started.map((f) => `started: ${repo}: ${f}`),
  ...stalled.map((s) => `stalled: ${repo}: ${s.path} ${s.task ?? "no task id"} ${s.status}`),
];

export type DebtStartInput = {
  readonly files: ReadonlyArray<string>;
  readonly texts: ReadonlyMap<string, string>;
  readonly startedKeys: ReadonlySet<string>;
  readonly keyOf: (f: string) => string;
  readonly queued: number;
  readonly maxQueued: number;
  readonly prefer?: DebtPrefer;
};

// Debt items to start: *.md under the dir with a known text, not started before (by run key),
// best-ranked first, while under the cap.
export const debtToStart = (
  { files, texts, startedKeys, keyOf, queued, maxQueued, prefer = "severity" }: DebtStartInput,
): ReadonlyArray<string> => {
  const fresh = files
    .filter((f) => f.endsWith(".md") && texts.has(f) && !startedKeys.has(keyOf(f)))
    .map((f) => ({ f, key: debtKey(f, texts.get(f) ?? "", prefer) }))
    .sort((a, b) => compareKeys(a.key, b.key))
    .map((x) => x.f);
  return fresh.slice(0, Math.max(0, maxQueued - queued));
};

export type DebtFeedPassInput = {
  readonly repo: string;
  readonly files: ReadonlyArray<string>;
  readonly texts: ReadonlyMap<string, string>;
  readonly runs: ReadonlyArray<DebtRun>;
  readonly liveIds: ReadonlySet<string>;
  readonly reviewingIds?: ReadonlySet<string>;
  readonly maxQueued: number;
  readonly prefer?: DebtPrefer;
};

export type DebtFeedPass = {
  readonly queued: number;
  readonly inReview: number;
  readonly toStart: ReadonlyArray<string>;
  readonly stalled: ReadonlyArray<StalledDebt>;
  readonly report: ReadonlyArray<string>;
};

// One repo's feed decision: what to start, what is stalled, and the report lines of the cf-debt result.
// A report with only stalled lines is not empty, so such a pass is never skipped as "nothing to feed".
export const debtFeedPass = (
  { repo, files, texts, runs, liveIds, reviewingIds, maxQueued, prefer }: DebtFeedPassInput,
): DebtFeedPass => {
  const keyOf = (f: string) => `cf/${repo}/debt/${f}/`;
  const { queued, inReview, startedKeys } = debtRunState(runs, liveIds, repo, reviewingIds);
  const toStart = debtToStart({ files, texts, startedKeys, keyOf, queued, maxQueued, prefer });
  const stalled = debtStalled(runs, liveIds, files, keyOf);
  return { queued, inReview, toStart, stalled, report: debtReportLines(repo, toStart, stalled) };
};

export const debtTitle = (path: string, body: string): string =>
  (/^#\s+(.+)$/m.exec(body)?.[1] ?? path.split("/").pop()?.replace(/\.md$/, "") ?? path).slice(0, 80);

// A closed item moves to the `resolved` directory next to the top `active` one (AGENTS.md, L32), even when it sits in a
// subdirectory of `active/`; it is never deleted. A path without an `active` segment falls back to its parent's sibling.
export const debtResolvedDir = (path: string): string => {
  const dirs = path.split("/").slice(0, -1);
  const active = dirs.indexOf("active");
  const base = active >= 0 ? dirs.slice(0, active) : dirs.slice(0, -1);
  return [...base, "resolved"].join("/") + "/";
};

export const debtBrief = (path: string, body: string): string => {
  const resolved = debtResolvedDir(path);
  return [
    `Fix this tech-debt item (${path}).`,
    `Close it in the same change: set \`Status: resolved\`, add a \`Resolved in: <task id>\` line with this run's own task id (T-NNNN; a squash merge has no commit sha before it lands, and the task's merge carries the fix), and \`git mv\` the file into \`${resolved}\`.`,
    "If it is not worth fixing or duplicates another item, set `Status: wontfix` and a `Closed: <date>, <reason>` line instead, and move it the same way. Never delete the file.",
    "",
    body,
  ].join("\n");
};

export type ConfigRead<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly reason: string };

// A repo config block through its schema decoder: a rejection becomes a reason the feed logs, never a thrown step failure.
export const readConfig = <T>(decode: (raw: unknown) => T, raw: unknown): ConfigRead<T> => {
  try {
    return { ok: true, value: decode(raw) };
  } catch (error) {
    return { ok: false, reason: error instanceof Error ? error.message : String(error) };
  }
};
