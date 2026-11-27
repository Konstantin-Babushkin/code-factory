// Pure decisions of cf-watch (alerts and reminders): no T3 globals, no I/O, so `node --test` covers
// them (t3/tests/watch.test.ts). cf-watch.ts imports this file dynamically with its mtime in the URL.
// It imports only types from policy.ts: a static runtime import would be served from the module cache
// after a policy-only change, so the few helpers it needs from there are private copies below.
import type { Hold, Pause } from "./policy.ts";

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const strings = (v: unknown): ReadonlyArray<string> => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const cut = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export const TELEGRAM_LIMIT = 4096;
export const EXCERPT_LIMIT = 600;
const DEFAULT_REMINDER_MS = 30 * 60000;
const DEFAULT_WORK_HOURS = "09:00-21:00";
const DEFAULT_TIMEZONE = "Asia/Singapore";
// Passes run every 5 min and drift by seconds: a reminder that is 1 min early still counts as due.
const REMINDER_SLACK_MS = 60000;

export const isRecentlyEnded = (endedAt: unknown, now: number, windowMs: number): boolean => {
  const at = Date.parse(String(endedAt ?? ""));
  return !Number.isNaN(at) && now - at < windowMs;
};

export type AlertSettings = {
  readonly telegramTokenFile: string | null;
  readonly chatId: string | null;
  readonly reminderEvery: string;
  readonly workHours: string;
  readonly timezone: string;
  readonly diskMinFreeGb: number;
  readonly diskPath: string;
};

const num = (v: unknown, fallback: number): number => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : fallback);

// config/alerts.json with defaults for every missing or mistyped field.
export const alertSettings = (raw: unknown): AlertSettings => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  return {
    telegramTokenFile: str(o.telegramTokenFile),
    chatId: str(o.chatId),
    reminderEvery: str(o.reminderEvery) ?? "30 minutes",
    workHours: str(o.workHours) ?? DEFAULT_WORK_HOURS,
    timezone: str(o.timezone) ?? DEFAULT_TIMEZONE,
    diskMinFreeGb: num(o.diskMinFreeGb, 1),
    diskPath: str(o.diskPath) ?? "/factory",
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
export const questionId = (runId: string, name: string, data: unknown): string => {
  const commit = str(asRecord(data).commit);
  return /^human-\d+$/.test(name) && commit !== null ? `${runId}/review/${commit}` : `${runId}/${name}`;
};

// The store key part of an identity: only characters that are safe in a key.
export const ledgerKey = (id: string): string => id.replace(/[^A-Za-z0-9._/-]/g, "_");

// null when `json` is not the list `t3 workflow questions --json` prints (bad output = no data).
export const parseQuestions = (json: string): ReadonlyArray<OpenQuestion> | null => {
  const text = json.trim();
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    try {
      value = JSON.parse(text.slice(text.indexOf("["), text.lastIndexOf("]") + 1));
    } catch {
      return null;
    }
  }
  if (!Array.isArray(value)) return null;
  const out: OpenQuestion[] = [];
  for (const item of value) {
    const q = asRecord(item);
    const runId = str(q.runId);
    const name = str(q.name);
    if (runId === null || name === null) continue;
    const request = asRecord(q.request);
    const data = asRecord(request.data);
    const links = (Array.isArray(request.links) ? request.links : []).map(asRecord)
      .flatMap((l) => (str(l.url) === null ? [] : [{ label: str(l.label) ?? "Link", url: String(l.url) }]));
    out.push({
      id: questionId(runId, name, data), runId, name, title: str(request.title) ?? name,
      choices: strings(request.choices), links,
      excerpt: cut(str(data.text) ?? str(data.reason) ?? "", EXCERPT_LIMIT),
    });
  }
  return out;
};

export const parseEvery = (text: string, fallbackMs: number = DEFAULT_REMINDER_MS): number => {
  const m = /^\s*(\d+)\s*(minutes?|hours?)\s*$/i.exec(text);
  const n = m ? Number(m[1]) : 0;
  if (!m || n <= 0) return fallbackMs;
  return n * (m[2]!.toLowerCase().startsWith("h") ? 3600000 : 60000);
};

// "HH:MM-HH:MM" as minutes of the day; start === end means all day; anything else is the default.
const parseWorkHours = (text: string): readonly [number, number] => {
  const m = /^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$/.exec(text);
  const ok = m !== null && Number(m[1]) < 24 && Number(m[3]) < 24 && Number(m[2]) < 60 && Number(m[4]) < 60;
  if (!ok) return parseWorkHours(DEFAULT_WORK_HOURS);
  return [Number(m[1]) * 60 + Number(m[2]), Number(m[3]) * 60 + Number(m[4])];
};

const localMinutes = (now: Date, timeZone: string): number => {
  const at = (zone: string) => {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(now);
    const part = (t: string) => Number(parts.find((p) => p.type === t)?.value);
    return part("hour") * 60 + part("minute");
  };
  try {
    return at(timeZone);
  } catch {
    return at(DEFAULT_TIMEZONE);
  }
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

// True when origin/main has `count` commits on the image's paths and the oldest is older than `minAgeMs`.
export const isImageStale = (commitTimes: string, now: number, minAgeMs: number): boolean => {
  const secs = commitTimes.split("\n").map((l) => Number(l.trim())).filter((n) => Number.isFinite(n) && n > 0);
  return secs.length > 0 && now - Math.min(...secs) * 1000 > minAgeMs;
};

export type LoadFailure = { readonly file: string; readonly reason: string };
// T3 0.1.12 logs `A workflow definitions file was not loaded` with {message, file, line?} as a span
// event of server.trace.ndjson (the event name is the pretty-printed JSON array of the log arguments).
export const parseLoadFailures = (ndjson: string, sinceMs: number): ReadonlyArray<LoadFailure> => {
  const out: LoadFailure[] = [];
  for (const line of ndjson.split("\n")) {
    if (!line.includes("was not loaded")) continue;
    let events: unknown;
    try {
      events = asRecord(JSON.parse(line)).events;
    } catch {
      continue;
    }
    for (const ev of Array.isArray(events) ? events : []) {
      const e = asRecord(ev);
      if (Number(e.timeUnixNano) / 1e6 < sinceMs || typeof e.name !== "string") continue;
      try {
        const args: unknown = JSON.parse(e.name);
        const [msg, detail] = Array.isArray(args) ? args : [];
        if (typeof msg !== "string" || !msg.includes("definitions file was not loaded")) continue;
        const d = asRecord(detail);
        out.push({ file: str(d.file) ?? "(unknown file)", reason: cut((str(d.message) ?? "").split("\n")[0] ?? "", 300) });
      } catch {
        continue;
      }
    }
  }
  return out;
};

export type Attempt =
  | { readonly kind: "logged" }
  | { readonly kind: "response"; readonly status: number; readonly ok: boolean }
  | { readonly kind: "error" };

// "recorded": the send was accepted (2xx and ok: true) or only logged; "retry": the next pass sends it again.
export const deliveryOutcome = (a: Attempt): "recorded" | "retry" => {
  if (a.kind === "logged") return "recorded";
  return a.kind === "response" && a.status >= 200 && a.status < 300 && a.ok ? "recorded" : "retry";
};

export const attemptNote = (a: Attempt): string =>
  a.kind === "response" ? `telegram ${a.status}${a.ok ? "" : " not ok"}` : a.kind === "error" ? "send failed" : "logged";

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

export const formatPaused = (title: string, id: string, detail: string): string =>
  message(tagLine("PAUSED", title), fact(detail), showCommand(title, id));

export const formatPause = (kind: "on" | "off", pause: Pause): string =>
  kind === "on" ? message("[PAUSE]", pause === null ? null : fact(`until ${pause.until}: ${pause.reason}`)) : "[PAUSE off]";

export const formatDisk = (kind: "low" | "recovered", path: string, freeGb: number, minGb: number): string =>
  kind === "low"
    ? message(`[DISK] ${path}`, `${freeGb.toFixed(2)} GB free, min ${minGb}`)
    : message(`[DISK ok] ${path}`, `${freeGb.toFixed(2)} GB free`);

export const formatLoadFailure = (f: LoadFailure): string => message(`[LOAD] ${f.file}`, fact(f.reason));

export const formatImageStale = (count: number, sha: string): string =>
  message(`[IMG] origin/main ${sha.slice(0, 7)}`, `${count} commit${count === 1 ? "" : "s"} behind, oldest > 2 h`);

export const formatHold = (kind: "on" | "off", repo: string, hold: Hold | null): string =>
  kind === "on" ? message(`[HOLD] ${repo}`, fact(hold?.reason ?? ""), `cf unhold ${repo}`) : `[HOLD off] ${repo}`;
