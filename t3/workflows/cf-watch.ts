// cf-watch (alerts and reminders), its own workflow file so its deploy and reload are independent of cf.ts.
// Design: docs/design/t3-workflows.md, docs/design/cf-ports.md. Deployed to ~/.t3/workflows by `make t3.deploy`,
// which writes cf.ts first and this file second: a deploy must never leave two definitions of cf-watch@1.
//
// The store keys below (`cf/pause`, `cf/hold/<repo>`, `cf/alerts/*`) are cf.ts's layout, read here only;
// this file cannot import cf.ts (the loader would register its workflows twice), hence the small copies.
import { execFile } from "node:child_process";
import { readdirSync, readFileSync, statfsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

// lib/ is loaded with the file's mtime in the URL (a static import is cached by the T3 loader); see cf.ts.
const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const { cut, holdRecord, holdTransition, isLiveStatus, isSha, slugify, tail } =
  (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const {
  alertSettings, attemptNote, deliveryOutcome, diskRecord, diskTransition, formatDisk, formatHold, formatImageStale,
  formatLoadFailure, formatNewQuestion, formatPause, formatPaused, formatReminders, formatStopped, isImageStale,
  isRecentlyEnded, ledgerKey, parseEvery, parseLoadFailures, parseQuestions, pauseRecord, pauseTransition,
  remindersFor, TELEGRAM_LIMIT,
} = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
type Attempt = import("./lib/watch.ts").Attempt;
type AlertSettings = import("./lib/watch.ts").AlertSettings;
type OpenQuestion = import("./lib/watch.ts").OpenQuestion;

const { workflow, step, skip, store, runs, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));

type Out = { code: number; out: string };
const run = (cmd: string, args: ReadonlyArray<string>, cwd: string, timeoutMin = 45) =>
  Effect.promise(
    () =>
      new Promise<Out>((resolve) => {
        execFile(cmd, [...args], { cwd, maxBuffer: 64 * 1024 * 1024, timeout: timeoutMin * 60 * 1000 },
          (error, stdout, stderr) => {
            const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
            resolve({ code, out: `${stdout}${stderr}` });
          });
      }),
  );

const loadRepos = Effect.sync(() => {
  const dir = `${DIR}config/repos/`;
  return readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => ({
    repo: f.slice(0, -5),
    raw: JSON.parse(readFileSync(dir + f, "utf8")) as Record<string, unknown>,
  }));
});

const pauseEntry = store.entry("cf/pause", Schema.Struct({ until: Schema.String, reason: Schema.String }));
const HOLD_PREFIX = "cf/hold/";
const Hold = Schema.Struct({
  since: Schema.String,
  reason: Schema.String,
  pr: Schema.NullOr(Schema.String),
  revertPr: Schema.NullOr(Schema.String),
  runId: Schema.NullOr(Schema.String),
});

// Every 5 min: a new cf question alerts at once; open ones are reminded every `reminderEvery` inside
// `workHours` (first pass of the day = one digest); stopped and paused runs, the usage pause, a
// workflow file that failed to load, low disk and a lagging image alert once. Telegram when a token
// file is configured (read at send time, never journaled or returned); otherwise alerts only land in
// the ledger under cf/alerts/ (`t3 workflow store list cf/alerts/`). Only an accepted send is
// recorded, so a refused or failed one is retried on the next pass. Decisions: lib/watch.ts.

const QState = Schema.Struct({ runId: Schema.String, firstSentAt: Schema.String, lastSentAt: Schema.String, title: Schema.String });
const Q_PREFIX = "cf/alerts/q/";
const qEntry = (id: string) => store.entry(`${Q_PREFIX}${ledgerKey(id)}`, QState);
const ledger = (key: string) => store.entry(`cf/alerts/${key}`, Schema.String);
const HOLD_LEDGER_KEY = "hold/";
const HOLD_LEDGER = `cf/alerts/${HOLD_LEDGER_KEY}`;
const LOG_DIR = `${homedir()}/.t3/userdata/logs/`;
const STOPPED_WINDOW_MS = 24 * 3600000;
const LOAD_SCAN_OVERLAP_MS = 30 * 60000; // re-scan so a refused send is retried; the ledger dedupes

const sendTelegram = (cfg: AlertSettings, text: string) =>
  Effect.promise(async (): Promise<Attempt> => {
    if (!cfg.telegramTokenFile || !cfg.chatId) return { kind: "logged" };
    try {
      const token = readFileSync(cfg.telegramTokenFile, "utf8").trim();
      const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(20000),
        body: JSON.stringify({ chat_id: cfg.chatId, text: cut(text, TELEGRAM_LIMIT), disable_web_page_preview: true }),
      });
      const body = (await res.json().catch(() => null)) as { ok?: unknown } | null;
      return { kind: "response", status: res.status, ok: body?.ok === true };
    } catch {
      return { kind: "error" };
    }
  });

const readOr = (path: string): string => {
  try { return readFileSync(path, "utf8"); } catch { return ""; }
};

const watchOnce = Effect.gen(function* () {
  const cfg = alertSettings(JSON.parse(readFileSync(`${DIR}config/alerts.json`, "utf8")));
  const now = Date.now();
  const iso = new Date(now).toISOString();
  const lines: string[] = [];

  // Sends `text`; true when accepted (recorded), false when the next pass should retry.
  const deliver = (text: string) =>
    Effect.gen(function* () {
      const attempt = yield* sendTelegram(cfg, text);
      const accepted = deliveryOutcome(attempt) === "recorded";
      const how = accepted ? (attempt.kind === "logged" ? "logged" : "sent") : `retry (${attemptNote(attempt)})`;
      lines.push(`${how}: ${cut(text.split("\n")[0] ?? "", 160)}`);
      return accepted;
    });
  const once = (key: string, text: string) =>
    Effect.gen(function* () {
      if (Option.isSome(yield* ledger(key).get)) return;
      if (yield* deliver(text)) yield* ledger(key).set(`${iso} ${cut(text.split("\n")[0] ?? "", 200)}`);
    });

  const all = yield* runs({ workflow: "cf" });
  const byId = new Map(all.map((r) => [String(r.id), r]));
  const titleOf = (id: string) => String(byId.get(id)?.title ?? id);
  const prevPass = Option.getOrNull(yield* ledger("last-pass").get);

  // Questions
  const asked = yield* run("t3", ["workflow", "questions", "--json"], DIR, 2);
  const parsed = asked.code === 0 ? parseQuestions(asked.out) : null;
  if (parsed === null) {
    lines.push(`questions: \`t3 workflow questions\` failed (${tail(asked.out.trim(), 120)}); no question alerts this pass`);
  } else {
    const open = new Map(parsed.filter((q) => byId.has(q.runId)).map((q) => [q.id, q]));
    const reminding: Array<{ q: OpenQuestion; state: typeof QState.Type }> = [];
    for (const q of open.values()) {
      const state = yield* qEntry(q.id).get;
      if (Option.isNone(state)) {
        if (yield* deliver(formatNewQuestion(titleOf(q.runId), q))) {
          yield* qEntry(q.id).set({ runId: q.runId, firstSentAt: iso, lastSentAt: iso, title: q.title });
        }
      } else reminding.push({ q, state: state.value });
    }
    const plan = remindersFor(reminding.map((r) => ({ id: r.q.id, lastSentAt: r.state.lastSentAt })), {
      now: new Date(now), prevPass, everyMs: parseEvery(cfg.reminderEvery), workHours: cfg.workHours, timeZone: cfg.timezone,
    });
    const due = reminding.filter((r) => plan.ids.includes(r.q.id));
    if (plan.mode !== "none" && (yield* deliver(formatReminders(due.map((r) => ({ runTitle: titleOf(r.q.runId), q: r.q })), plan.mode === "digest")))) {
      for (const r of due) yield* qEntry(r.q.id).set({ ...r.state, lastSentAt: iso });
    }
    // An answered question keeps its state until its run ends: a PR-gate timeout closes human-K briefly.
    for (const e of yield* store.entries(Q_PREFIX, QState)) {
      if (!isLiveStatus(byId.get(e.value.runId)?.status)) {
        yield* store.entry(e.key, QState).delete;
      }
    }
  }

  // Stopped (last 24 h) and paused runs
  for (const r of all) {
    const id = String(r.id);
    const status = String(r.status);
    const detail = String(r.detail ?? "");
    if (status === "stopped" && isRecentlyEnded(r.endedAt, now, STOPPED_WINDOW_MS)) {
      yield* once(`run/${id}/stopped`, formatStopped(String(r.title), id, detail));
    } else if (status === "paused") {
      yield* once(`run/${id}/paused-${slugify(detail)}`, formatPaused(String(r.title), id, detail));
    }
  }

  // Usage pause
  const pause = Option.getOrNull(yield* pauseEntry.get);
  const prevPause = Option.getOrNull(yield* ledger("pause").get);
  const change = pauseTransition(prevPause, pause, now);
  const pauseNow = pauseRecord(pause, now);
  if (change === "none") { if (prevPause !== pauseNow) yield* ledger("pause").set(pauseNow); }
  else if (yield* deliver(formatPause(change, pause, prevPause))) yield* ledger("pause").set(pauseNow);

  // Repo holds (cf@3 live test failed, or `cf hold`): one alert when a hold turns on, one when it turns off
  const holds = yield* store.entries(HOLD_PREFIX, Hold);
  const recorded = yield* store.entries(HOLD_LEDGER, Schema.String);
  const heldRepos = new Set([...holds.map((e) => e.key.slice(HOLD_PREFIX.length)), ...recorded.map((e) => e.key.slice(HOLD_LEDGER.length))]);
  for (const repo of heldRepos) {
    const hold = holds.find((e) => e.key === `${HOLD_PREFIX}${repo}`)?.value ?? null;
    const prevHold = Option.getOrNull(yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).get);
    const move = holdTransition(prevHold, hold);
    const holdNow = holdRecord(hold);
    if (move === "none") { if (prevHold !== holdNow) yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).set(holdNow); }
    else if (yield* deliver(formatHold(move, repo, hold, prevHold))) yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).set(holdNow);
  }

  // A workflow file that failed to load
  const since = (prevPass === null ? now : Date.parse(prevPass)) - LOAD_SCAN_OVERLAP_MS;
  const failures = parseLoadFailures(`${readOr(`${LOG_DIR}server.trace.ndjson`)}\n${readOr(`${LOG_DIR}server.trace.ndjson.1`)}`, since);
  for (const f of failures) yield* once(`load/${slugify(f.file)}/${slugify(f.reason)}`, formatLoadFailure(f));

  // Disk
  try {
    const fs = statfsSync(cfg.diskPath);
    const freeGb = (fs.bavail * fs.bsize) / 1024 ** 3;
    const prevDisk = Option.getOrNull(yield* ledger("disk").get);
    const move = diskTransition(prevDisk, freeGb, cfg.diskMinFreeGb);
    const diskNow = diskRecord(freeGb, cfg.diskMinFreeGb);
    if (move === "none") { if (prevDisk !== diskNow) yield* ledger("disk").set(diskNow); }
    else if (yield* deliver(formatDisk(move, cfg.diskPath, freeGb, cfg.diskMinFreeGb))) yield* ledger("disk").set(diskNow);
  } catch {
    lines.push(`disk: cannot read free space of ${cfg.diskPath}; skipped`);
  }

  // Image behind origin/main
  const revision = readOr(`${homedir()}/code-factory/t3/REVISION`).trim();
  const home = (yield* loadRepos).find((r) => r.repo === "code-factory")?.raw;
  if (!isSha(revision) || home === undefined) {
    lines.push("image: no REVISION or no code-factory repo config; lag check skipped");
  } else {
    const project = String(home.project);
    const base = `origin/${String(home.baseRef ?? "main")}`;
    const head = (yield* run("git", ["rev-parse", base], project)).out.trim();
    const missed = yield* run("git", ["log", "--format=%ct", `${revision}..${base}`, "--", "t3", "infra", "Makefile"], project);
    if (missed.code !== 0 || !isSha(head)) lines.push(`image: cannot compare ${revision.slice(0, 7)} with ${base}; skipped`);
    else if (isImageStale(missed.out, now, 2 * 3600000)) {
      yield* once(`image/${head}`, formatImageStale(missed.out.split("\n").filter(Boolean).length, head));
    }
  }

  yield* ledger("last-pass").set(iso);
  return lines;
});

workflow("cf-watch", { version: 1, payload: Tick, triggers: [every("5 minutes")] },
  Effect.fn(function* () {
    const sent = yield* step("watch", { returns: Schema.Array(Schema.String) }, watchOnce);
    if (sent.length === 0) return yield* skip("nothing to alert");
    return sent;
  }));
