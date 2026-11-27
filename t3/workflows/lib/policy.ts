// Pure policy for cf.ts: no T3 globals, no I/O, so `node --test` covers it (t3/tests/).
// cf.ts imports this file dynamically with its mtime in the URL, so the T3 module cache is bypassed:
// `make t3.deploy` hot-reloads a change here. It also stamps the deployed cf.ts with a hash of lib/,
// because the loader re-evaluates a workflow file only when its bytes change.

export const tail = (s: string, n = 4000): string => (s.length > n ? `…${s.slice(-n)}` : s);

// The live test's output as the step returns it: at most 4000 characters, the end of the output.
export const LIVE_TAIL_LIMIT = 4000;
export const liveTail = (out: string): string =>
  out.length > LIVE_TAIL_LIMIT ? `…${out.slice(-(LIVE_TAIL_LIMIT - 1))}` : out;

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
// YOLO (L54) turns a human gate into an auto gate: it still asks on questions or high ambiguity.
export const effectiveGateMode = (mode: GateMode, isYolo: boolean): GateMode =>
  isYolo && mode === "human" ? "auto" : mode;

export type PostMerge = { readonly command: string | null; readonly timeoutMinutes: number };
export type YoloSettings = { readonly isYolo: boolean; readonly postMerge: PostMerge };
const DEFAULT_POST_MERGE_MINUTES = 30;
// `yolo` and `postMerge` of a repo config; a missing or mistyped field takes its default, so the
// configs written before cf@3 keep working. Only `yolo: true` turns YOLO on.
export const yoloSettings = (raw: unknown): YoloSettings => {
  const o = asRecord(raw);
  const pm = asRecord(o.postMerge);
  const minutes = pm.timeoutMinutes;
  return {
    isYolo: o.yolo === true,
    postMerge: {
      command: str(pm.command),
      timeoutMinutes: typeof minutes === "number" && Number.isFinite(minutes) && minutes > 0 ? minutes : DEFAULT_POST_MERGE_MINUTES,
    },
  };
};

export type Standing = { readonly state: string; readonly checks: string };
export type ChecksVerdict =
  | { readonly kind: "merge" | "fix" | "ask" | "merged" }
  | { readonly kind: "closed"; readonly reason: string };
// What a YOLO run does once `pullRequests.wait` returned `standing` (null = the wait timed out).
// Merged or closed ends the wait whatever the checks say, so the state is read first.
export const checksVerdict = (standing: Standing | null): ChecksVerdict => {
  if (standing === null) return { kind: "ask" };
  const state = standing.state.toLowerCase();
  if (state === "merged") return { kind: "merged" };
  if (state !== "open") return { kind: "closed", reason: `PR ${state || "state unknown"} on GitHub` };
  if (standing.checks === "passing" || standing.checks === "none") return { kind: "merge" };
  return { kind: standing.checks === "failing" ? "fix" : "ask" };
};

export type MergeOutcome = "merged" | "conflict" | "other";
// What a refused YOLO merge means, from `gh pr view --json mergeable,mergeStateStatus,state` read after
// the refusal. conflict (the PR conflicts with the base, or the base moved): rebase in a fix round.
// GitHub computes mergeability lazily: a read still UNKNOWN after polling counts as a conflict when the
// refusal text says "merge conflicts". other (blocked, unknown, closed, unreadable): a person decides.
export const mergeOutcome = (prJson: string, refusal: string): MergeOutcome => {
  let d: { state?: unknown; mergeable?: unknown; mergeStateStatus?: unknown };
  try {
    d = JSON.parse(prJson) as typeof d;
  } catch {
    return "other";
  }
  if (d === null || typeof d !== "object") return "other";
  if (String(d.state ?? "").toUpperCase() === "MERGED") return "merged";
  if (String(d.state ?? "").toUpperCase() !== "OPEN") return "other";
  const mergeable = String(d.mergeable ?? "").toUpperCase();
  if (mergeable === "CONFLICTING") return "conflict";
  if (mergeable === "UNKNOWN" && /merge conflicts/i.test(refusal)) return "conflict";
  return ["DIRTY", "BEHIND"].includes(String(d.mergeStateStatus ?? "").toUpperCase()) ? "conflict" : "other";
};

// `sh` arguments for a configured command. A login shell sources /etc/profile, which resets PATH and
// drops the server's own entries (where `t3` lives): the server PATH is put back in front of the command.
export const shellArgs = (command: string, serverPath: string | undefined): ReadonlyArray<string> => {
  if (!serverPath) return ["-lc", command];
  const quoted = `'${serverPath.replaceAll("'", `'\\''`)}'`;
  return ["-lc", `PATH=${quoted}:"$PATH"; export PATH; ${command}`];
};

export type Hold = {
  readonly since: string;
  readonly reason: string;
  readonly pr: string | null;
  readonly revertPr: string | null;
  readonly runId: string | null;
};
export const isHeld = (hold: Hold | null): boolean => hold !== null;

// What cf/alerts/hold/<repo> records: "on:<since>" while that hold is set, else "off".
export const holdRecord = (hold: Hold | null): string => (hold === null ? "off" : `on:${hold.since}`);
export const holdTransition = (prevRecorded: string | null, hold: Hold | null): "on" | "off" | "none" => {
  if (hold !== null) return prevRecorded === holdRecord(hold) ? "none" : "on";
  return prevRecorded?.startsWith("on:") ? "off" : "none";
};

// The fresh worktree of origin/<base> that the post-merge command runs in: one per run.
export const liveDirName = (runId: string): string => `cf-live-${runId.replace(/[^A-Za-z0-9]/g, "").slice(-24)}`;

type PrListItem = { readonly url: string; readonly title: string; readonly body: string };
// The open revert PR of PR `number` (GitHub titles it `Revert "<title>"` and says `Reverts <repo>#<n>`).
export const pickRevertPr = (listJson: string, number: string, prTitle: string): string | null => {
  if (!/^\d+$/.test(number)) return null;
  let list: unknown;
  try {
    list = JSON.parse(listJson);
  } catch {
    return null;
  }
  const items = (Array.isArray(list) ? list : []).map(asRecord)
    .map((x): PrListItem => ({ url: str(x.url) ?? "", title: str(x.title) ?? "", body: str(x.body) ?? "" }));
  const byBody = new RegExp(`\\bReverts\\s+\\S*#${number}\\b`);
  const hit = items.find((x) => x.url !== "" && byBody.test(x.body))
    ?? items.find((x) => x.url !== "" && x.title.startsWith("Revert") && x.title.includes(prTitle));
  return hit?.url ?? null;
};

// `git revert` arguments for a merge commit with `parents` parents: a merge commit needs `-m 1`.
export const revertArgs = (sha: string, parents: number): ReadonlyArray<string> =>
  parents > 1 ? ["revert", "--no-edit", "-m", "1", sha] : ["revert", "--no-edit", sha];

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

// ---------- shared by the cf body and cf-watch (the alert decisions are in watch.ts) ----------

// A run that has not ended; liveCfRuns and cf-watch's question-state prune use the same set.
export const isLiveStatus = (status: unknown): boolean => ["running", "waiting", "paused"].includes(String(status));

export const cut = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export const isSha = (s: string): boolean => /^[0-9a-f]{40}$/.test(s);

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const strings = (v: unknown): ReadonlyArray<string> => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

export type Pause = { readonly until: string; readonly reason: string } | null;

// Whole minutes left of the pause, rounded up; 0 with no entry or an expired one.
export const pauseRemainingMinutes = (pause: Pause, now: number): number =>
  pause === null ? 0 : Math.max(0, Math.ceil((Date.parse(pause.until) - now) / 60000));

// cf@4 waits on the cf-pause channel at most this long before it re-reads the pause, so a pause that
// was extended or shortened is noticed even when no signal comes (L57).
export const PAUSE_RECHECK_MINUTES = 10;
export const pauseWaitMinutes = (remaining: number): number => Math.min(remaining, PAUSE_RECHECK_MINUTES);

// Same default as alertSettings in watch.ts (a test keeps them equal); the spend day boundaries use it.
export const DEFAULT_TIMEZONE = "Asia/Singapore";

// ---------- USD spend limits (cf@3, L55) ----------

export type Budget = { readonly perTask: number | null; readonly perDay: number | null };
const limitOf = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null);
// `budgetUsd` of a repo config; missing, mistyped or non-positive means off (null).
export const budgetSettings = (raw: unknown): Budget => {
  const b = asRecord(asRecord(raw).budgetUsd);
  return { perTask: limitOf(b.perTask), perDay: limitOf(b.perDay) };
};
export const isBudgetOn = (b: Budget): boolean => b.perTask !== null || b.perDay !== null;

// USD per million tokens. The cache-write tiers differ: 5 minutes costs 1.25x the input price,
// 1 hour 2x (Claude Code asks for 1 hour, so it is the one that matters).
export type Price = {
  readonly input: number;
  readonly output: number;
  readonly cacheWrite5m: number;
  readonly cacheWrite1h: number;
  readonly cacheRead: number;
};
export type PriceTable = Readonly<Record<string, Price>>;

// Seeded from v1 (init_defaults.py, Anthropic pricing page 2026-11-17); the 1h write rate is 2x input.
export const DEFAULT_PRICES: PriceTable = {
  "claude-sonnet-5-5": { input: 2, output: 10, cacheWrite5m: 2.5, cacheWrite1h: 4, cacheRead: 0.1 },
  "claude-opus-5-5": { input: 4, output: 20, cacheWrite5m: 5, cacheWrite1h: 8, cacheRead: 0.2 },
  "claude-haiku-5-5": { input: 0.5, output: 2.5, cacheWrite5m: 0.625, cacheWrite1h: 1, cacheRead: 0.05 },
};

const rate = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null);

// config/prices.json (model -> rates) over the defaults. An entry needs `input` and `output`; the
// cache rates default to 1.25x, 2x and 0.1x of `input`. A mistyped entry is ignored.
export const priceTable = (raw: unknown): PriceTable => {
  const out: Record<string, Price> = { ...DEFAULT_PRICES };
  for (const [model, entry] of Object.entries(asRecord(raw))) {
    const e = asRecord(entry);
    const input = rate(e.input);
    const output = rate(e.output);
    if (input === null || output === null) continue;
    out[model] = {
      input,
      output,
      cacheWrite5m: rate(e.cacheWrite5m) ?? input * 1.25,
      cacheWrite1h: rate(e.cacheWrite1h) ?? input * 2,
      cacheRead: rate(e.cacheRead) ?? input * 0.1,
    };
  }
  return out;
};

export type Usage = {
  readonly id: string;
  readonly model: string;
  readonly at: number;
  readonly input: number;
  readonly output: number;
  readonly write5m: number;
  readonly write1h: number;
  readonly read: number;
};

const count = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : 0);

// One transcript line; null for anything that is not an assistant message with usage.
// Claude Code repeats a message once per content block (same `message.id`, same usage): dedupeUsage.
export const parseUsageLine = (line: string): Usage | null => {
  let o: unknown;
  try {
    o = JSON.parse(line);
  } catch {
    return null;
  }
  const rec = asRecord(o);
  if (rec.type !== "assistant") return null;
  const msg = asRecord(rec.message);
  const id = str(msg.id);
  const model = str(msg.model);
  const u = asRecord(msg.usage);
  const at = Date.parse(String(rec.timestamp ?? ""));
  if (id === null || model === null || Object.keys(u).length === 0 || Number.isNaN(at)) return null;
  const split = asRecord(u.cache_creation);
  const hasSplit = "ephemeral_5m_input_tokens" in split || "ephemeral_1h_input_tokens" in split;
  return {
    id, model, at,
    input: count(u.input_tokens),
    output: count(u.output_tokens),
    // Without the split every cache write counts as 1 hour: never under-counts.
    write5m: hasSplit ? count(split.ephemeral_5m_input_tokens) : 0,
    write1h: hasSplit ? count(split.ephemeral_1h_input_tokens) : count(u.cache_creation_input_tokens),
    read: count(u.cache_read_input_tokens),
  };
};

// First occurrence of each message id wins.
export const dedupeUsage = <U extends Usage>(usages: ReadonlyArray<U>): ReadonlyArray<U> => {
  const seen = new Set<string>();
  return usages.filter((u) => (seen.has(u.id) ? false : (seen.add(u.id), true)));
};

const tokenCount = (u: Usage): number => u.input + u.output + u.write5m + u.write1h + u.read;
const dearest = (prices: PriceTable): Price =>
  Object.values(prices).reduce((a, b) => (b.output > a.output ? b : a));

// An unknown model with tokens counts at the dearest known price and is reported by name.
export const usageUsd = (u: Usage, prices: PriceTable): { usd: number; isUnknown: boolean } => {
  const known = prices[u.model];
  const p = known ?? dearest(prices);
  const usd = (u.input * p.input + u.output * p.output + u.write5m * p.cacheWrite5m + u.write1h * p.cacheWrite1h + u.read * p.cacheRead) / 1e6;
  return { usd, isUnknown: known === undefined && tokenCount(u) > 0 };
};

// `cf-T-0108-…` in a Claude Code project dir name (the dir is the session's cwd with `/` and `.`
// as `-`, here a T3 worktree `~/.t3/worktrees/<project>/cf-T-NNNN-<slug>-<hash>`). The trailing
// `-` keeps T-0101 apart from T-01011.
export const taskDirId = (dirName: string): string | null => /(?:^|-)cf-([A-Z]-\d+)-/.exec(dirName)?.[1] ?? null;

export type TaggedUsage = Usage & { readonly task: string };
export type Spend = {
  readonly tasks: Readonly<Record<string, number>>;
  readonly dayUsd: number;
  readonly unknownModels: ReadonlyArray<string>;
};

const zoneCache = new Map<string, Intl.DateTimeFormat>();
const dayFormat = (timeZone: string): Intl.DateTimeFormat => {
  const hit = zoneCache.get(timeZone);
  if (hit) return hit;
  let f: Intl.DateTimeFormat;
  try {
    f = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  } catch {
    f = dayFormat(DEFAULT_TIMEZONE);
  }
  zoneCache.set(timeZone, f);
  return f;
};
const dayKey = (ms: number, timeZone: string): string => dayFormat(timeZone).format(ms);

export const isSameLocalDay = (a: number, b: number, timeZone: string): boolean => dayKey(a, timeZone) === dayKey(b, timeZone);

const MINUTE = 60000;
const SEARCH_SPAN = 36 * 60 * MINUTE; // longer than any local day
// First minute of the local day of `now` and of the next one (ms). Binary search on the date, so
// DST and any offset work; the date changes once inside the span.
export const dayBounds = (now: number, timeZone: string): { start: number; end: number } => {
  const key = dayKey(now, timeZone);
  const base = Math.floor(now / MINUTE) * MINUTE;
  // `inside` has today's date, `outside` has not; returns the first minute on the outside.
  const search = (outside: number): number => {
    let [i, o] = [base, outside];
    while (Math.abs(o - i) > MINUTE) {
      const mid = i + Math.trunc((o - i) / MINUTE / 2) * MINUTE;
      if (dayKey(mid, timeZone) === key) i = mid;
      else o = mid;
    }
    return o;
  };
  return { start: search(base - SEARCH_SPAN) + MINUTE, end: search(base + SEARCH_SPAN) };
};

// The global pause ends at the next 00:00 in `timeZone`.
export const nextLocalMidnight = (now: number, timeZone: string): string => new Date(dayBounds(now, timeZone).end).toISOString();

// An existing later pause is never shortened.
export const laterPause = (existingUntil: string | null, until: string): string =>
  existingUntil !== null && Date.parse(existingUntil) > Date.parse(until) ? existingUntil : until;

// Spend per task id in `taskIds` (all time) and of every usage dated today.
export const spendOf = (
  usages: ReadonlyArray<TaggedUsage>, prices: PriceTable, taskIds: ReadonlyArray<string>, now: number, timeZone: string,
): Spend => {
  const tasks: Record<string, number> = Object.fromEntries(taskIds.map((id) => [id, 0]));
  const unknown = new Set<string>();
  let dayUsd = 0;
  for (const u of dedupeUsage(usages)) {
    const { usd, isUnknown } = usageUsd(u, prices);
    if (isUnknown) unknown.add(u.model);
    if (u.task in tasks) tasks[u.task] += usd;
    if (isSameLocalDay(u.at, now, timeZone)) dayUsd += usd;
  }
  return { tasks, dayUsd, unknownModels: [...unknown].sort() };
};

export type BudgetVerdict = "ok" | "stop-task" | "pause-day";
// The task limit wins when both trip: stopping the run also ends its spending.
export const budgetVerdict = (b: Budget, taskUsd: number, dayUsd: number): BudgetVerdict => {
  if (b.perTask !== null && taskUsd >= b.perTask) return "stop-task";
  if (b.perDay !== null && dayUsd >= b.perDay) return "pause-day";
  return "ok";
};

export const usdText = (n: number): string => `$${n.toFixed(2)}`;
export const budgetStopReason = (taskUsd: number, perTask: number): string =>
  `spend limit: task spent ${usdText(taskUsd)}, per-task limit ${usdText(perTask)}`;
export const budgetPauseReason = (dayUsd: number, perDay: number): string =>
  `spend limit: ${usdText(dayUsd)} spent today across cf tasks, per-day limit ${usdText(perDay)}`;
export const budgetNote = (unknownModels: ReadonlyArray<string>): string =>
  unknownModels.length ? `unpriced models counted at the dearest known price: ${unknownModels.join(", ")}` : "";
