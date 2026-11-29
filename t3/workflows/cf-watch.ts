// cf-watch (alerts and reminders), its own workflow file so its deploy and reload are independent of cf.ts.
// Design: docs/design/t3-workflows.md, docs/design/cf-ports.md. Deployed to ~/.t3/workflows by `make t3.deploy`,
// which writes cf.ts first and this file second: a deploy must never leave two definitions of cf-watch@1.
//
// The store keys below (`cf/pause`, `cf/hold/<repo>`, `cf/alerts/*`) are cf.ts's layout, read here only;
// this file cannot import cf.ts (the loader would register its workflows twice), hence the small copies.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

// lib/ is loaded with the file's mtime in the URL (a static import is cached by the T3 loader); see cf.ts.
const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const { NO_OPEN_SHIFT, cut, holdRecord, holdTransition, isLiveStatus, isSha, slugify, tail } =
  (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const GIT_PORT = fileURLToPath(new URL("./lib/ports/git.ts", import.meta.url));
const { createGitPort } =
  (await import(`./lib/ports/git.ts?v=${statSync(GIT_PORT).mtimeMs}`)) as typeof import("./lib/ports/git.ts");
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const {
  alertSettings, attemptNote, chatBridgeRecord, chatBridgeTransition, deliveryOutcome, diskRecord, diskTransition, formatChatBridgeOff, formatDisk, formatHold, formatImageStale,
  formatLoadFailure, formatNewQuestion, formatPause, formatPaused, formatReminders, formatSettingsRejected, formatStopped, homeRepo, isImageStale,
  isRecentlyEnded, ledgerAction, ledgerKey, loadFailuresSince, openQuestion, parseEvery, pauseRecord, pauseTransition,
  loadScanSince, prunableLedgerKeys, remindersFor, settingsRecord, settingsTransition, watcherStopAlerts,
} = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
const TG = fileURLToPath(new URL("./lib/tg.ts", import.meta.url));
const { chatSettings } = (await import(`./lib/tg.ts?v=${statSync(TG).mtimeMs}`)) as typeof import("./lib/tg.ts");
const HOST_PORT = fileURLToPath(new URL("./lib/ports/host.ts", import.meta.url));
const { createHost } = (await import(`./lib/ports/host.ts?v=${statSync(HOST_PORT).mtimeMs}`)) as typeof import("./lib/ports/host.ts");
const NOTIFY = fileURLToPath(new URL("./lib/ports/notify.ts", import.meta.url));
const { createNotify } = (await import(`./lib/ports/notify.ts?v=${statSync(NOTIFY).mtimeMs}`)) as typeof import("./lib/ports/notify.ts");
const T3CLI = fileURLToPath(new URL("./lib/ports/t3cli.ts", import.meta.url));
const { createT3Cli } = (await import(`./lib/ports/t3cli.ts?v=${statSync(T3CLI).mtimeMs}`)) as typeof import("./lib/ports/t3cli.ts");
const T3LOG = fileURLToPath(new URL("./lib/ports/t3log.ts", import.meta.url));
const { T3_LOG_DIR, createT3Log } = (await import(`./lib/ports/t3log.ts?v=${statSync(T3LOG).mtimeMs}`)) as typeof import("./lib/ports/t3log.ts");
type OpenQuestion = import("./lib/watch.ts").OpenQuestion;

const { workflow, step, skip, store, runs, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));

const git = createGitPort({ log: (line) => console.error(line) });

const t3cli = createT3Cli({ cwd: DIR, log: (line) => console.error(line) });
const t3log = createT3Log({ dir: T3_LOG_DIR, log: (line) => console.error(line) });

const host = createHost({ log: (line) => console.error(line) });
const loadRepos = Effect.sync(() => {
  const read = host.repoConfigs(`${DIR}config/repos/`);
  if (!read.ok) throw new Error(read.reason);
  return read.value;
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
// `workHours` (first pass of the day = one digest); stopped and paused runs, a stopped cf-watcher tick (once per reason per day), the usage pause, a
// workflow file that failed to load, low disk and a lagging image alert once. Telegram when a token
// file is configured (read at send time, never journaled or returned); otherwise alerts only land in
// the ledger under cf/alerts/ (`t3 workflow store list cf/alerts/`). Only an accepted send is
// recorded, so a refused or failed one is retried on the next pass. Decisions: lib/watch.ts.

const QState = Schema.Struct({ runId: Schema.String, firstSentAt: Schema.String, lastSentAt: Schema.String, title: Schema.String });
const Q_PREFIX = "cf/alerts/q/";
const qEntry = (id: string) => store.entry(`${Q_PREFIX}${ledgerKey(id)}`, QState);
const LEDGER_PREFIX = "cf/alerts/";
const RUN_LEDGER = `${LEDGER_PREFIX}run/`;
const IMAGE_LEDGER = `${LEDGER_PREFIX}image/`;
const LOAD_LEDGER = `${LEDGER_PREFIX}load/`;
const ledger = (key: string) => store.entry(`${LEDGER_PREFIX}${key}`, Schema.String);
const HOLD_LEDGER_KEY = "hold/";
const HOLD_LEDGER = `cf/alerts/${HOLD_LEDGER_KEY}`;
const STOPPED_WINDOW_MS = 24 * 3600000;
const LOAD_SCAN_OVERLAP_MS = 30 * 60000; // re-scan so a refused send is retried; the ledger dedupes

const readOr = (path: string): string => {
  const read = host.readText(path);
  return read.ok ? read.value : "";
};

// What every alert source of one pass shares. `lines` is the pass's report; `deliver` and `once` are bound to it.
type Pass = {
  readonly now: number;
  readonly iso: string;
  readonly cfg: ReturnType<typeof alertSettings>;
  // The alerts.json keys the cf-tg chat bridge needs and does not have; empty when the bridge can run.
  readonly chatMissing: ReadonlyArray<string>;
  readonly prevPass: string | null;
  readonly lines: string[];
  readonly runs: ReadonlyArray<T3Types.Run>;
  readonly watcherRuns: ReadonlyArray<T3Types.Run>;
  // Sends `text`; true when accepted (recorded), false when the next pass should retry.
  readonly deliver: (text: string) => Effect.Effect<boolean>;
  // One alert per ledger key until pruneLedger deletes it (only once its source can no longer fire for it).
  readonly once: (key: string, text: string) => Effect.Effect<void>;
};

const titleOf = (pass: Pass, id: string): string => String(pass.runs.find((r) => String(r.id) === id)?.title ?? id);

// The one rule that turns a state change into an alert and its ledger record: no move only refreshes a stale record;
// a move alerts, and is recorded only when the send was accepted, so a refused one is retried on the next pass.
type Transition<M extends string> = {
  readonly key: string;
  readonly prev: string | null;
  readonly move: M | "none";
  readonly current: string;
  readonly text: (move: M) => string;
};
const recordTransition = <M extends string>(pass: Pass, t: Transition<M>) =>
  Effect.gen(function* () {
    const action = ledgerAction(t.move, t.prev, t.current);
    if (action === "record") yield* ledger(t.key).set(t.current);
    else if (action === "deliver" && (yield* pass.deliver(t.text(t.move as M)))) yield* ledger(t.key).set(t.current);
  });

const questionAlerts = (pass: Pass) =>
  Effect.gen(function* () {
    const { now, iso, cfg, prevPass, lines } = pass;
    const byId = new Map(pass.runs.map((r) => [String(r.id), r]));
    const asked = yield* Effect.promise(() => t3cli.openQuestions());
    if (!asked.ok) {
      lines.push(`questions: \`t3 workflow questions\` failed (${tail(asked.reason, 120)}); no question alerts this pass`);
      return;
    }
    const open = new Map(asked.questions.map(openQuestion).filter((q) => byId.has(q.runId)).map((q) => [q.id, q]));
    const reminding: Array<{ q: OpenQuestion; state: typeof QState.Type }> = [];
    for (const q of open.values()) {
      const state = yield* qEntry(q.id).get;
      if (Option.isNone(state)) {
        if (yield* pass.deliver(formatNewQuestion(titleOf(pass, q.runId), q))) {
          yield* qEntry(q.id).set({ runId: q.runId, firstSentAt: iso, lastSentAt: iso, title: q.title });
        }
      } else reminding.push({ q, state: state.value });
    }
    const plan = remindersFor(reminding.map((r) => ({ id: r.q.id, lastSentAt: r.state.lastSentAt })), {
      now: new Date(now), prevPass, everyMs: parseEvery(cfg.reminderEvery), workHours: cfg.workHours, timeZone: cfg.timezone,
    });
    const due = reminding.filter((r) => plan.ids.includes(r.q.id));
    if (plan.mode !== "none" && (yield* pass.deliver(formatReminders(due.map((r) => ({ runTitle: titleOf(pass, r.q.runId), q: r.q })), plan.mode === "digest")))) {
      for (const r of due) yield* qEntry(r.q.id).set({ ...r.state, lastSentAt: iso });
    }
    // An answered question keeps its state until its run ends: a PR-gate timeout closes human-K briefly.
    for (const e of yield* store.entries(Q_PREFIX, QState)) {
      if (!isLiveStatus(byId.get(e.value.runId)?.status)) {
        yield* store.entry(e.key, QState).delete;
      }
    }
  });

// Stopped (last 24 h) and paused runs
const runAlerts = (pass: Pass) =>
  Effect.gen(function* () {
    for (const r of pass.runs) {
      const id = String(r.id);
      const status = String(r.status);
      const detail = String(r.detail ?? "");
      if (status === "stopped" && isRecentlyEnded(r.endedAt, pass.now, STOPPED_WINDOW_MS)) {
        yield* pass.once(`run/${id}/stopped`, formatStopped(String(r.title), id, detail));
      } else if (status === "paused") {
        yield* pass.once(`run/${id}/paused-${slugify(detail)}`, formatPaused(String(r.title), id, detail));
      }
    }
  });

// cf-watcher ticks that ended `stopped` with a reason: the watcher is broken, once per reason per day
const watcherAlerts = (pass: Pass) =>
  Effect.gen(function* () {
    const stopped = pass.watcherRuns.map((r) => ({ status: String(r.status), detail: String(r.detail ?? ""), endedAt: r.endedAt }));
    for (const a of watcherStopAlerts(stopped, pass.now, STOPPED_WINDOW_MS, pass.cfg.timezone, NO_OPEN_SHIFT)) {
      yield* pass.once(a.key, a.text);
    }
  });

const pauseAlert = (pass: Pass) =>
  Effect.gen(function* () {
    const pause = Option.getOrNull(yield* pauseEntry.get);
    const prev = Option.getOrNull(yield* ledger("pause").get);
    yield* recordTransition(pass, {
      key: "pause", prev, move: pauseTransition(prev, pause, pass.now), current: pauseRecord(pause, pass.now),
      text: (move) => formatPause(move, pause),
    });
  });

// Repo holds (cf@3 live test failed, or `cf hold`): one alert when a hold turns on, one when it turns off
const holdAlerts = (pass: Pass) =>
  Effect.gen(function* () {
    const holds = yield* store.entries(HOLD_PREFIX, Hold);
    const recorded = yield* store.entries(HOLD_LEDGER, Schema.String);
    const heldRepos = new Set([...holds.map((e) => e.key.slice(HOLD_PREFIX.length)), ...recorded.map((e) => e.key.slice(HOLD_LEDGER.length))]);
    for (const repo of heldRepos) {
      const hold = holds.find((e) => e.key === `${HOLD_PREFIX}${repo}`)?.value ?? null;
      const key = `${HOLD_LEDGER_KEY}${repo}`;
      const prev = Option.getOrNull(yield* ledger(key).get);
      yield* recordTransition(pass, { key, prev, move: holdTransition(prev, hold), current: holdRecord(hold), text: (move) => formatHold(move, repo, hold) });
    }
  });

// A workflow file that failed to load
const loadAlerts = (pass: Pass) =>
  Effect.gen(function* () {
    const since = loadScanSince(pass.prevPass, pass.now, LOAD_SCAN_OVERLAP_MS);
    for (const f of loadFailuresSince(t3log.events({ modifiedSinceMs: since }), since)) {
      yield* pass.once(`load/${slugify(f.file)}/${slugify(f.reason)}`, formatLoadFailure(f));
    }
  });

const diskAlert = (pass: Pass) =>
  Effect.gen(function* () {
    const { cfg } = pass;
    const free = host.freeDiskGb(cfg.diskPath);
    if (!free.ok) {
      pass.lines.push(`disk: cannot read free space of ${cfg.diskPath}; skipped`);
      return;
    }
    const prev = Option.getOrNull(yield* ledger("disk").get);
    yield* recordTransition(pass, {
      key: "disk", prev, move: diskTransition(prev, free.value, cfg.diskMinFreeGb), current: diskRecord(free.value, cfg.diskMinFreeGb),
      text: (move) => formatDisk(move, cfg.diskPath, free.value, cfg.diskMinFreeGb),
    });
  });

// A timezone, workHours or reminderEvery in alerts.json that failed its format check and runs on its default.
const settingsAlert = (pass: Pass) =>
  Effect.gen(function* () {
    const { rejected } = pass.cfg;
    if (rejected.length > 0) pass.lines.push(`settings: alerts.json ${rejected.join(", ")} rejected; defaults in use`);
    const prev = Option.getOrNull(yield* ledger("settings").get);
    yield* recordTransition(pass, {
      key: "settings", prev, move: settingsTransition(prev, rejected), current: settingsRecord(rejected),
      text: () => formatSettingsRejected(rejected),
    });
  });

// The cf-tg chat bridge (L67) stays off while a key it needs is unset: one alert per distinct set of missing keys.
const chatBridgeAlert = (pass: Pass) =>
  Effect.gen(function* () {
    const prev = Option.getOrNull(yield* ledger("chat-bridge").get);
    yield* recordTransition(pass, {
      key: "chat-bridge", prev, move: chatBridgeTransition(prev, pass.chatMissing), current: chatBridgeRecord(pass.chatMissing),
      text: () => formatChatBridgeOff(pass.chatMissing),
    });
  });

// Image behind origin/main; returns the resolved head (null when it could not be resolved).
const imageAlert = (pass: Pass) =>
  Effect.gen(function* () {
    const revision = readOr(`${host.env("HOME") ?? ""}/code-factory/t3/REVISION`).trim();
    const raw = (yield* loadRepos).find((r) => r.repo === "code-factory")?.raw;
    const home = raw === undefined ? null : homeRepo(raw);
    if (!isSha(revision) || home === null) {
      pass.lines.push("image: no REVISION or no code-factory repo config; lag check skipped");
      return null;
    }
    const base = `origin/${home.baseRef}`;
    const head = yield* Effect.promise(() => git.resolveRef(home.project, base));
    const missed = yield* Effect.promise(() => git.commitsBehind(home.project, revision, base, ["t3", "infra", "Makefile"]));
    if (!missed.ok || head === null) pass.lines.push(`image: cannot compare ${revision.slice(0, 7)} with ${base}; skipped`);
    else if (isImageStale(missed.committedAt.join("\n"), pass.now, 2 * 3600000)) {
      yield* pass.once(`image/${head}`, formatImageStale(missed.committedAt.length, head));
    }
    return head;
  });

// Deletes the `once` keys whose alert can no longer fire (decision: prunableLedgerKeys). Lists only the run/, image/ and
// load/ prefixes: the q/ rows under cf/alerts/ are structs and would fail the String schema.
const pruneLedger = (pass: Pass, head: string | null) =>
  Effect.gen(function* () {
    const listed = [
      ...(yield* store.entries(RUN_LEDGER, Schema.String)),
      ...(yield* store.entries(IMAGE_LEDGER, Schema.String)),
      ...(yield* store.entries(LOAD_LEDGER, Schema.String)),
    ];
    const runs = pass.runs.map((r) => ({ id: String(r.id), status: String(r.status), endedAt: r.endedAt }));
    const stale = prunableLedgerKeys(
      listed.map((e) => ({ key: e.key.slice(LEDGER_PREFIX.length), value: e.value })),
      { runs, now: pass.now, stoppedWindowMs: STOPPED_WINDOW_MS, head, loadScanSinceMs: loadScanSince(pass.prevPass, pass.now, LOAD_SCAN_OVERLAP_MS) },
    );
    for (const key of stale) yield* ledger(key).delete;
    if (stale.length > 0) pass.lines.push(`ledger: pruned ${stale.length} of ${listed.length} once keys`);
  });

const watchOnce = Effect.gen(function* () {
  const alerts = host.configJson(`${DIR}config`, "alerts.json");
  if (!alerts.ok) throw new Error(alerts.reason);
  const cfg = alertSettings(alerts.value);
  const now = Date.now();
  const iso = new Date(now).toISOString();
  const lines: string[] = [];
  const chat = chatSettings(alerts.value);
  const notify = createNotify({ tokenFile: cfg.telegramTokenFile, chatId: cfg.chatId });

  const deliver = (text: string) =>
    Effect.gen(function* () {
      const attempt = yield* Effect.promise(() => notify.send(text));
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

  const pass: Pass = {
    now, iso, cfg, lines, deliver, once, chatMissing: chat.ok ? [] : chat.missing,
    prevPass: Option.getOrNull(yield* ledger("last-pass").get),
    runs: yield* runs({ workflow: "cf" }),
    watcherRuns: yield* runs({ workflow: "cf-watcher" }),
  };
  yield* questionAlerts(pass);
  yield* runAlerts(pass);
  yield* watcherAlerts(pass);
  yield* pauseAlert(pass);
  yield* holdAlerts(pass);
  yield* loadAlerts(pass);
  yield* diskAlert(pass);
  const head = yield* imageAlert(pass);
  yield* settingsAlert(pass);
  yield* chatBridgeAlert(pass);
  yield* pruneLedger(pass, head);

  yield* ledger("last-pass").set(iso);
  return lines;
});

workflow("cf-watch", { version: 1, payload: Tick, triggers: [every("5 minutes")] },
  Effect.fn(function* () {
    const sent = yield* step("watch", { returns: Schema.Array(Schema.String) }, watchOnce);
    if (sent.length === 0) return yield* skip("nothing to alert");
    return sent;
  }));
