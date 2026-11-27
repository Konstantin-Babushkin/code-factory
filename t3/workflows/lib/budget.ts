// USD spend limits (cf@3, L55): config, price table, transcript usage lines, sums and verdicts.
// Pure: no T3 globals, no I/O, no runtime import of another lib module (a static one would be served from the T3
// module cache after a change there), so `node --test` covers it. cf.ts imports this file dynamically with its mtime in the URL.

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

// Same default as alertSettings in watch.ts (a test keeps them equal).
export const DEFAULT_TIMEZONE = "Asia/Singapore";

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
