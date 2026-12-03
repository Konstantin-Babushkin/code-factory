// Pure decisions of cf-watch (alerts and reminders): no T3 globals, no I/O, so `node --test` covers
// them (t3/tests/watch.test.ts). cf-watch.ts imports this file dynamically with its mtime in the URL.
// It imports only types from policy.ts: a static runtime import would be served from the module cache
// after a policy-only change, so the few helpers it needs from there are private copies below. The one allowed runtime
// import is zone.ts (the shared zone fallback), and it has that cache problem: a zone.ts-only change reaches a running
// T3 only after this file is touched or edited (cf.ts and cf-watch.ts key their dynamic import on its mtime).
import type { Hold, Pause } from "./policy.ts";
import type { NotifyResult } from "./ports/notify.ts";
import type { T3Question } from "./ports/t3cli.ts";
import type { T3LogEvent } from "./ports/t3log.ts";
import { DEFAULT_TIMEZONE, isKnownZone, localDateFormatter, zoneFormatter } from "./zone.ts";

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const cut = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export const EXCERPT_LIMIT = 600;
const DEFAULT_REMINDER_MS = 30 * 60000;
const DEFAULT_WORK_HOURS = "09:00-21:00";
// Passes run every 5 min and drift by seconds: a reminder that is 1 min early still counts as due.
const REMINDER_SLACK_MS = 60000;

export const isRecentlyEnded = (endedAt: unknown, now: number, windowMs: number): boolean => {
  const at = Date.parse(String(endedAt ?? ""));
  return !Number.isNaN(at) && now - at < windowMs;
};

export type LedgerRun = { readonly id: string; readonly status: string; readonly endedAt: unknown };

const isLiveRun = (status: string): boolean => ["running", "waiting", "paused"].includes(status);

export type LedgerEntry = { readonly key: string; readonly value: string };
export type LedgerContext = {
  readonly runs: ReadonlyArray<LedgerRun>;
  readonly now: number;
  readonly stoppedWindowMs: number;
  readonly head: string | null;
  readonly loadScanSinceMs: number;
};

// Where this pass's log scan for load failures starts: the previous pass minus the overlap that retries a refused send.
export const loadScanSince = (prevPass: string | null, now: number, overlapMs: number): number =>
  (prevPass === null ? now : Date.parse(prevPass)) - overlapMs;

// The `once` keys (relative to cf/alerts/) whose alert source can no longer fire for them, so deleting them
// never causes a repeat alert: an `image/<sha>` key once origin/main moved past sha (never while head is unknown),
// a `run/<id>/stopped` key once the run is not a stopped run inside the alert window, a `run/<id>/paused-*` key
// once the run has ended or is gone, a `load/…` key once its alert time (the value starts with the ISO time) is before
// the log scan start: the failure was logged at or before that time, and no later scan starts earlier (the previous pass
// only moves forward), so none can see it again. A load key with an unreadable time is kept.
// Keys of any other shape are left alone.
export const prunableLedgerKeys = (entries: ReadonlyArray<LedgerEntry>, ctx: LedgerContext): ReadonlyArray<string> => {
  const byId = new Map(ctx.runs.map((r) => [r.id, r]));
  return entries.filter(({ key, value }) => {
    const image = /^image\/([0-9a-f]{40})$/.exec(key);
    if (image !== null) return ctx.head !== null && image[1] !== ctx.head;
    if (key.startsWith("load/")) return Date.parse(value.split(" ")[0] ?? "") < ctx.loadScanSinceMs;
    const run = /^run\/([^/]+)\/(stopped|paused-.*)$/.exec(key);
    if (run === null) return false;
    const r = byId.get(run[1]!);
    if (run[2] === "stopped") return !(r?.status === "stopped" && isRecentlyEnded(r.endedAt, ctx.now, ctx.stoppedWindowMs));
    return r === undefined || !isLiveRun(r.status);
  }).map((e) => e.key);
};

const localDate = (at: number, timeZone: string): string => localDateFormatter(timeZone)(at);

export type WatcherRun = { readonly status: string; readonly detail: string; readonly endedAt: unknown };
export type WatcherAlert = { readonly key: string; readonly text: string };

// FNV-1a 32-bit over the UTF-16 code units, as 8 hex digits: a stable short fingerprint, no node:* import.
const fingerprint = (text: string): string => {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  return (h >>> 0).toString(16).padStart(8, "0");
};

// A cf-watcher tick that ended `stopped` for a reason other than "no open shift" means the watcher itself is broken
// (bad config, bad model, failing agent). One alert per reason per local day, not per 20-min tick: the key carries both.
// The key is the day, a readable slug cut to 40 characters, and a fingerprint of the whole reason: reasons that share
// their first 40 characters (a common prefix plus a different cause) stay distinct.
export const watcherStopAlerts = (
  watcherRuns: ReadonlyArray<WatcherRun>, now: number, windowMs: number, timeZone: string, idleReason: string,
): ReadonlyArray<WatcherAlert> => {
  const alerts = new Map<string, WatcherAlert>();
  for (const r of watcherRuns) {
    const reason = r.detail.trim();
    if (r.status !== "stopped" || reason === "" || reason === idleReason || !isRecentlyEnded(r.endedAt, now, windowMs)) continue;
    const slug = reason.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
    const key = `watcher/${localDate(Date.parse(String(r.endedAt)), timeZone)}/${slug}-${fingerprint(reason)}`;
    if (!alerts.has(key)) alerts.set(key, { key, text: formatWatcherStopped(reason) });
  }
  return [...alerts.values()];
};

// The fields whose text is checked against its format; a bad one is reported and the default is used.
export type CheckedField = "timezone" | "workHours" | "reminderEvery";
const CHECKED_FIELDS: ReadonlyArray<CheckedField> = ["timezone", "workHours", "reminderEvery"];
const DEFAULT_EVERY = "30 minutes";
const CHECKED_DEFAULTS: Readonly<Record<CheckedField, string>> = {
  timezone: DEFAULT_TIMEZONE, workHours: DEFAULT_WORK_HOURS, reminderEvery: DEFAULT_EVERY,
};

export type AlertSettings = {
  readonly telegramTokenFile: string | null;
  readonly chatId: string | null;
  readonly reminderEvery: string;
  readonly workHours: string;
  readonly timezone: string;
  readonly diskMinFreeGb: number;
  readonly diskPath: string;
  readonly rejected: ReadonlyArray<CheckedField>;
};

const num = (v: unknown, fallback: number): number => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : fallback);

const IS_VALID: Readonly<Record<CheckedField, (text: string) => boolean>> = {
  timezone: isKnownZone,
  workHours: (text) => workHoursRange(text) !== null,
  reminderEvery: (text) => everyMs(text) !== null,
};

// config/alerts.json with defaults for every missing or mistyped field. A given but malformed timezone,
// workHours or reminderEvery takes its default too and is named in `rejected`, so the operator is told.
export const alertSettings = (raw: unknown): AlertSettings => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  const given: Readonly<Record<CheckedField, string | null>> = {
    timezone: str(o.timezone), workHours: str(o.workHours), reminderEvery: str(o.reminderEvery),
  };
  const rejected = CHECKED_FIELDS.filter((f) => given[f] !== null && !IS_VALID[f](given[f]!));
  const checked = (f: CheckedField): string => (given[f] !== null && !rejected.includes(f) ? given[f] : CHECKED_DEFAULTS[f]);
  return {
    telegramTokenFile: str(o.telegramTokenFile),
    chatId: str(o.chatId),
    reminderEvery: checked("reminderEvery"),
    workHours: checked("workHours"),
    timezone: checked("timezone"),
    diskMinFreeGb: num(o.diskMinFreeGb, 1),
    diskPath: str(o.diskPath) ?? "/factory",
    rejected,
  };
};

export type Link = { readonly label: string; readonly url: string };
export type OpenQuestion = {
  readonly id: string;
  readonly runId: string;
  readonly name: string;
  readonly title: string;
  readonly choices: ReadonlyArray<string>;
  readonly links: ReadonlyArray<Link>;
  readonly excerpt: string;
};

// One identity per question: the PR gate re-asks `human-K` every 2 h for the same commit, which is
// one question; a new commit, a revised spec (spec-gate-2) or a re-failed step is a new one.
export const questionId = (runId: string, name: string, commit: string | null): string =>
  /^human-\d+$/.test(name) && commit !== null ? `${runId}/review/${commit}` : `${runId}/${name}`;

// The store key part of an identity: only characters that are safe in a key.
export const ledgerKey = (id: string): string => id.replace(/[^A-Za-z0-9._/-]/g, "_");

export const openQuestion = (q: T3Question): OpenQuestion => ({
  id: questionId(q.runId, q.name, q.commit), runId: q.runId, name: q.name, title: q.title,
  choices: q.choices, links: q.links, excerpt: cut(q.detail, EXCERPT_LIMIT),
});

const everyMs = (text: string): number | null => {
  const m = /^\s*(\d+)\s*(minutes?|hours?)\s*$/i.exec(text);
  const n = m ? Number(m[1]) : 0;
  if (!m || n <= 0) return null;
  return n * (m[2]!.toLowerCase().startsWith("h") ? 3600000 : 60000);
};

// cf-pr-sync (L81) from config/alerts.json: how often the sync runs and how many PRs one pass reads. A given but malformed
// value takes its default and is named in `rejected`. `every` is the text the trigger takes.
export type PrSyncSettings = { readonly every: string; readonly maxReads: number; readonly rejected: ReadonlyArray<"prSyncEvery" | "prSyncMaxReads"> };
export const PR_SYNC_DEFAULT_EVERY = "5 minutes";
export const PR_SYNC_DEFAULT_MAX_READS = 20;
export const prSyncSettings = (raw: unknown): PrSyncSettings => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  const every = typeof o.prSyncEvery === "string" ? everyMs(o.prSyncEvery) : null;
  const reads = o.prSyncMaxReads;
  const isEveryBad = o.prSyncEvery !== undefined && o.prSyncEvery !== null && every === null;
  const isReadsGood = typeof reads === "number" && Number.isInteger(reads) && reads > 0;
  const isReadsBad = reads !== undefined && reads !== null && !isReadsGood;
  return {
    every: every === null ? PR_SYNC_DEFAULT_EVERY : every % 3600000 === 0 ? `${every / 3600000} ${every === 3600000 ? "hour" : "hours"}` : `${every / 60000} ${every === 60000 ? "minute" : "minutes"}`,
    maxReads: isReadsGood ? reads : PR_SYNC_DEFAULT_MAX_READS,
    rejected: [...(isEveryBad ? ["prSyncEvery" as const] : []), ...(isReadsBad ? ["prSyncMaxReads" as const] : [])],
  };
};

export const parseEvery = (text: string, fallbackMs: number = DEFAULT_REMINDER_MS): number => everyMs(text) ?? fallbackMs;

// "HH:MM-HH:MM" as minutes of the day (start === end means all day); null when malformed.
const workHoursRange = (text: string): readonly [number, number] | null => {
  const m = /^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$/.exec(text);
  const ok = m !== null && Number(m[1]) < 24 && Number(m[3]) < 24 && Number(m[2]) < 60 && Number(m[4]) < 60;
  return ok ? [Number(m[1]) * 60 + Number(m[2]), Number(m[3]) * 60 + Number(m[4])] : null;
};

const parseWorkHours = (text: string): readonly [number, number] =>
  workHoursRange(text) ?? parseWorkHours(DEFAULT_WORK_HOURS);

const localMinutes = (now: Date, timeZone: string): number => {
  const parts = zoneFormatter("en-GB", timeZone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(now);
  const part = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return part("hour") * 60 + part("minute");
};

// Start bound inclusive, end exclusive; a range with start after end crosses midnight.
export const isInWorkHours = (now: Date, workHours: string, timeZone: string): boolean => {
  const [start, end] = parseWorkHours(workHours);
  const t = localMinutes(now, timeZone);
  if (start === end) return true;
  return start < end ? t >= start && t < end : t >= start || t < end;
};

export const isReminderDue = (lastSentAt: string | null, now: number, everyMs: number, inHours: boolean): boolean => {
  if (!inHours) return false;
  const last = Date.parse(lastSentAt ?? "");
  return Number.isNaN(last) || now - last >= everyMs - REMINDER_SLACK_MS;
};

export type Timing = {
  readonly now: Date;
  readonly prevPass: string | null;
  readonly everyMs: number;
  readonly workHours: string;
  readonly timeZone: string;
};

// First pass inside working hours after one outside (or none recorded): digest of every open question.
export const isDigestDue = (t: Timing): boolean => {
  if (!isInWorkHours(t.now, t.workHours, t.timeZone)) return false;
  const prev = Date.parse(t.prevPass ?? "");
  return Number.isNaN(prev) || !isInWorkHours(new Date(prev), t.workHours, t.timeZone);
};

export type Known = { readonly id: string; readonly lastSentAt: string };
// `open` is the questions already alerted that are still open: answered ones never appear here.
export const remindersFor = (
  open: ReadonlyArray<Known>, t: Timing,
): { readonly mode: "digest" | "reminder" | "none"; readonly ids: ReadonlyArray<string> } => {
  if (open.length === 0) return { mode: "none", ids: [] };
  if (isDigestDue(t)) return { mode: "digest", ids: open.map((k) => k.id) };
  const inHours = isInWorkHours(t.now, t.workHours, t.timeZone);
  const due = open.filter((k) => isReminderDue(k.lastSentAt, t.now.getTime(), t.everyMs, inHours));
  return due.length === 0 ? { mode: "none", ids: [] } : { mode: "reminder", ids: due.map((k) => k.id) };
};

// What cf/alerts/pause records: "on:<until>" while the usage pause is on, else "off".
export const pauseRecord = (pause: Pause, now: number): string =>
  pause !== null && Date.parse(pause.until) > now ? `on:${pause.until}` : "off";

export const pauseTransition = (prevRecorded: string | null, pause: Pause, now: number): "on" | "off" | "none" => {
  const wasOn = prevRecorded?.startsWith("on:") ?? false;
  const isOn = pauseRecord(pause, now) !== "off";
  if (isOn) return wasOn ? "none" : "on";
  return wasOn ? "off" : "none";
};

export const diskRecord = (freeGb: number, minGb: number): "low" | "ok" => (freeGb < minGb ? "low" : "ok");
export const diskTransition = (prevRecorded: string | null, freeGb: number, minGb: number): "low" | "recovered" | "none" => {
  const cur = diskRecord(freeGb, minGb);
  if (cur === "low") return prevRecorded === "low" ? "none" : "low";
  return prevRecorded === "low" ? "recovered" : "none";
};

// What a recorded transition does to its ledger entry: "none" (nothing changed), "record" (no alert, the stored
// value is stale), "deliver" (alert first, record only when the send is accepted).
export const ledgerAction = (move: string, recorded: string | null, current: string): "none" | "record" | "deliver" => {
  if (move !== "none") return "deliver";
  return recorded === current ? "none" : "record";
};

// What cf/alerts/settings records: the rejected field names, or "ok".
export const settingsRecord = (rejected: ReadonlyArray<CheckedField>): string => (rejected.length === 0 ? "ok" : rejected.join(","));
// An alert only for a rejected set that differs from the recorded one; clearing it only refreshes the record.
export const settingsTransition = (prevRecorded: string | null, rejected: ReadonlyArray<CheckedField>): "rejected" | "none" =>
  rejected.length > 0 && prevRecorded !== settingsRecord(rejected) ? "rejected" : "none";

// The cf-tg chat bridge stays off while an alerts.json key it needs is unset (L68): one alert for each distinct set of missing keys.
export const chatBridgeRecord = (missing: ReadonlyArray<string>): string => (missing.length === 0 ? "on" : missing.join(","));
export const chatBridgeTransition = (prevRecorded: string | null, missing: ReadonlyArray<string>): "off" | "none" =>
  missing.length > 0 && prevRecorded !== chatBridgeRecord(missing) ? "off" : "none";
export const formatChatBridgeOff = (missing: ReadonlyArray<string>): string =>
  message("[TG] cf-tg chat bridge is off", fact(`alerts.json: ${missing.join(", ")} not set`));

export type HomeRepo = { readonly project: string; readonly baseRef: string };
// The checkout and base branch of the code-factory repo config (config/repos/<repo>.json); null when `project` is missing.
export const homeRepo = (raw: Readonly<Record<string, unknown>>): HomeRepo | null => {
  const project = str(raw.project);
  return project === null ? null : { project, baseRef: str(raw.baseRef) ?? "main" };
};

// True when origin/main has `count` commits on the image's paths and the oldest is older than `minAgeMs`.
export const isImageStale = (commitTimes: string, now: number, minAgeMs: number): boolean => {
  const secs = commitTimes.split("\n").map((l) => Number(l.trim())).filter((n) => Number.isFinite(n) && n > 0);
  return secs.length > 0 && now - Math.min(...secs) * 1000 > minAgeMs;
};

export type LoadFailure = { readonly file: string; readonly reason: string };
// The load failures logged at or after `sinceMs`.
export const loadFailuresSince = (events: ReadonlyArray<T3LogEvent>, sinceMs: number): ReadonlyArray<LoadFailure> =>
  events.flatMap((e) => (e.kind === "loadFailure" && e.atMs >= sinceMs ? [{ file: e.file, reason: cut(e.reason, 300) }] : []));

// "recorded": the send was accepted or only logged; "retry": the next pass sends it again.
export const deliveryOutcome = (a: NotifyResult): "recorded" | "retry" =>
  a.kind === "sent" || a.kind === "logged" ? "recorded" : "retry";

export const attemptNote = (a: NotifyResult): string => {
  if (a.kind === "rejected") return a.status >= 200 && a.status < 300 ? `telegram ${a.status} not ok` : `telegram ${a.status}`;
  return a.kind === "failed" ? "send failed" : a.kind;
};

// Every message is `[TAG] <T-NNNN> <title>`, an optional fact line and an optional command-or-link line.
const TITLE_LIMIT = 50;
const FACT_LIMIT = 120;
const MAX_REMINDER_LINES = 10;

const oneLine = (s: string): string => s.replace(/\s+/g, " ").trim();
const fact = (s: string): string => cut(oneLine(s), FACT_LIMIT);
const message = (...lines: ReadonlyArray<string | null>): string =>
  lines.filter((l): l is string => l !== null && l !== "").join("\n");

// The run title is `T-NNNN <task title>` (cf.ts); a title without the id is kept whole.
const splitRunTitle = (runTitle: string): { readonly taskId: string | null; readonly title: string } => {
  const m = /^(T-\d+)(?:\s+(.*))?$/s.exec(runTitle.trim());
  return m ? { taskId: m[1]!, title: cut(oneLine(m[2] ?? ""), TITLE_LIMIT) } : { taskId: null, title: cut(oneLine(runTitle), TITLE_LIMIT) };
};
const tagLine = (tag: string, runTitle: string): string => {
  const { taskId, title } = splitRunTitle(runTitle);
  return message([`[${tag}]`, taskId, title].filter((x) => x !== null && x !== "").join(" "));
};
const taskRef = (runTitle: string): string => {
  const { taskId, title } = splitRunTitle(runTitle);
  return taskId ?? title;
};

export const formatNewQuestion = (runTitle: string, q: OpenQuestion): string =>
  message(
    tagLine("Q", runTitle),
    q.choices.length ? `${q.name}: ${q.choices.join(" | ")}` : q.name,
    q.excerpt ? fact(q.excerpt) : (q.links[0]?.url ?? null),
  );

// A reminder or the morning digest: one line per open question, the rest as `+N more`.
export const formatReminders = (
  items: ReadonlyArray<{ readonly runTitle: string; readonly q: OpenQuestion }>, isDigest: boolean,
): string => {
  const head = isDigest ? `[AM] ${items.length} open` : `[Q×${items.length}] ${items.length} open`;
  const rows = items.slice(0, MAX_REMINDER_LINES).map(({ runTitle, q }) =>
    fact(`${taskRef(runTitle)} ${q.name}${q.choices.length ? `: ${q.choices.join(" | ")}` : ""}`));
  const more = items.length > MAX_REMINDER_LINES ? `+${items.length - MAX_REMINDER_LINES} more` : null;
  return message(head, ...rows, more);
};

const showCommand = (runTitle: string, runId: string): string => `cf show ${splitRunTitle(runTitle).taskId ?? runId}`;

export const formatStopped = (title: string, id: string, detail: string): string =>
  message(tagLine("STOP", title), fact(detail), showCommand(title, id));

export const formatWatcherStopped = (reason: string): string => message("[WATCHER] tick stopped", fact(reason));

export const formatPaused = (title: string, id: string, detail: string): string =>
  message(tagLine("PAUSED", title), fact(detail), showCommand(title, id));

export const formatPause = (kind: "on" | "off", pause: Pause): string =>
  kind === "on" ? message("[PAUSE]", pause === null ? null : fact(`until ${pause.until}: ${pause.reason}`)) : "[PAUSE off]";

export const formatDisk = (kind: "low" | "recovered", path: string, freeGb: number, minGb: number): string =>
  kind === "low"
    ? message(`[DISK] ${path}`, `${freeGb.toFixed(2)} GB free, min ${minGb}`)
    : message(`[DISK ok] ${path}`, `${freeGb.toFixed(2)} GB free`);

export const formatSettingsRejected = (rejected: ReadonlyArray<CheckedField>): string =>
  message(
    `[CFG] alerts.json: bad ${rejected.join(", ")}`,
    fact(`default used: ${rejected.map((f) => `${f}=${CHECKED_DEFAULTS[f]}`).join(", ")}`),
  );

export const formatLoadFailure = (f: LoadFailure): string => message(`[LOAD] ${f.file}`, fact(f.reason));

export const formatImageStale = (count: number, sha: string): string =>
  message(`[IMG] origin/main ${sha.slice(0, 7)}`, `${count} commit${count === 1 ? "" : "s"} behind, oldest > 2 h`);

export const formatHold = (kind: "on" | "off", repo: string, hold: Hold | null): string =>
  kind === "on" ? message(`[HOLD] ${repo}`, fact(hold?.reason ?? ""), `cf unhold ${repo}`) : `[HOLD off] ${repo}`;
