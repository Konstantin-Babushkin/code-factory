// cf-watcher: the clock of the watcher role (L63, amended by L64). Every 20 min a tick reads the shift (config/watcher.json,
// the override `cf/shift/watcher` in the store); when `cron` holds it, the tick finds the shift's one thread (its id is
// `cf/watcher/thread/<shift>/<date>`) and starts, wakes or leaves it (cf-watcher@2). The agent in that thread plays
// `.ai_skills/watcher/SKILL.md` for the whole shift and the human chats with it there. The decisions (shiftAt,
// threadAction, the messages) are pure and live in lib/policy.ts; the thread I/O is lib/watcher-thread.ts; this file only
// wires them. Its own file so a deploy and reload are independent of cf.ts and cf-watch.ts (see cf-watch.ts for why
// each top-level file loads lib/ dynamically).
//
// A tick that does nothing ends `stopped`, never `skipped`, so the runs stay visible in `t3 workflow list`: no open
// shift, a busy thread (no wake piles up behind a turn), a thread that cannot be read, a failed thread call. The tick
// never runs an agent and never waits for the watcher's turn; a run ends as data, never pauses for a person.
// cf-watcher@1 (one agent per tick, L63) keeps its body, without the trigger, until its last run has ended.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const { NO_OPEN_SHIFT, WATCHER_AGENT_TIMEOUT, cut, isCronShift, shiftAt, tail, watcherBrief, watcherSettings, watcherThreadKey } =
  (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const { alertSettings, homeRepo } = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
const WATCHER_THREAD = fileURLToPath(new URL("./lib/watcher-thread.ts", import.meta.url));
const { tendShiftThread } =
  (await import(`./lib/watcher-thread.ts?v=${statSync(WATCHER_THREAD).mtimeMs}`)) as typeof import("./lib/watcher-thread.ts");
const T3CLI = fileURLToPath(new URL("./lib/ports/t3cli.ts", import.meta.url));
const { createT3Cli } = (await import(`./lib/ports/t3cli.ts?v=${statSync(T3CLI).mtimeMs}`)) as typeof import("./lib/ports/t3cli.ts");
const HOST_PORT = fileURLToPath(new URL("./lib/ports/host.ts", import.meta.url));
const { createHost } = (await import(`./lib/ports/host.ts?v=${statSync(HOST_PORT).mtimeMs}`)) as typeof import("./lib/ports/host.ts");

const { workflow, step, agent, stop, store, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));
const host = createHost({ log: (line) => console.error(line) });
const t3cli = createT3Cli({ cwd: DIR, log: (line) => console.error(line) });

const overrideEntry = store.entry("cf/shift/watcher", Schema.Struct({ until: Schema.optional(Schema.String), holder: Schema.String }));

const Shift = Schema.Struct({
  name: Schema.String, holder: Schema.String, date: Schema.String, at: Schema.String,
  project: Schema.String, instanceId: Schema.String, model: Schema.String,
});
// What a tick found: the shift cron holds (null when none), or what is wrong with its config. A config problem is
// returned as data, not thrown: whether `step.try` turns a thrown defect into a failure is unverified on T3 0.1.12,
// and a tick must never pause.
const Found = Schema.Struct({ shift: Schema.NullOr(Shift), problem: Schema.NullOr(Schema.String) });
type Found = typeof Found.Type;
type Shift = typeof Shift.Type;

const problem = (reason: string): Found => ({ shift: null, problem: reason });

const readShift = Effect.gen(function* () {
  const alerts = host.configJson(`${DIR}config`, "alerts.json");
  if (!alerts.ok) return problem(alerts.reason);
  const file = host.configJson(`${DIR}config`, "watcher.json");
  if (!file.ok) return problem(file.reason);
  const settings = watcherSettings(file.value);
  if (!settings.ok) return problem(settings.reason);
  const now = new Date();
  const stored = Option.getOrNull(yield* overrideEntry.get);
  const override = stored === null ? null : { until: stored.until ?? null, holder: stored.holder };
  const shift = shiftAt(now, { timeZone: alertSettings(alerts.value).timezone, shifts: settings.value.shifts }, override);
  if (shift === null || !isCronShift(shift)) {
    yield* Effect.logInfo(`cf-watcher: ${shift === null ? "no shift" : `shift ${shift.name} held by ${shift.holder}`} at ${now.toISOString()}; the clock does not act`);
    return { shift: null, problem: null } satisfies Found;
  }
  const repos = host.repoConfigs(`${DIR}config/repos/`);
  if (!repos.ok) return problem(repos.reason);
  const raw = repos.value.find((r) => r.repo === "code-factory")?.raw;
  const home = raw === undefined ? null : homeRepo(raw);
  if (home === null) return problem("config/repos/code-factory.json has no project; the watcher needs the code-factory checkout");
  yield* Effect.logInfo(`cf-watcher: shift ${shift.name} ${shift.date} held by cron at ${now.toISOString()}`);
  return { shift: { ...shift, at: now.toISOString(), project: home.project, ...settings.value.model }, problem: null } satisfies Found;
});

// The open shift cron holds; a tick without one stops here.
const openShift = Effect.gen(function* () {
  // step.try: an override entry that does not fit its schema fails the read; the tick ends instead of pausing.
  const read = yield* step.try("shift", { returns: Found }, readShift);
  if (read.outcome === "failed") return yield* stop(`cannot read the shift: ${tail(read.reason, 300)}`);
  if (read.value.problem !== null) return yield* stop(`cannot read the shift: ${tail(read.value.problem, 300)}`);
  const shift = read.value.shift;
  if (shift === null) return yield* stop(NO_OPEN_SHIFT);
  return shift;
});

// cf-watcher@1: one agent per tick. Live runs of it end within WATCHER_AGENT_TIMEOUT; delete this body after that.
workflow("cf-watcher", { version: 1, payload: Tick },
  Effect.fn(function* () {
    const shift = yield* openShift;
    const watched = yield* agent.try("watch", {
      project: shift.project,
      model: { instanceId: shift.instanceId, model: shift.model },
      runtimeMode: "full-access",
      timeout: WATCHER_AGENT_TIMEOUT,
      title: `cf-watcher: ${shift.name} ${shift.date}`,
      brief: watcherBrief(shift, shift.at),
    });
    if (watched.outcome === "failed") return yield* stop(`watcher agent failed: ${tail(watched.reason, 300)}`);
    return cut(watched.value, 500);
  }));

const Tended = Schema.Struct({ kind: Schema.String, text: Schema.String });

// Everything that touches the shift's thread is this one step: the key is read first and written right after a start,
// so a replay of a step that already ran never starts a second thread for the shift.
const tendThread = (shift: Shift) =>
  Effect.gen(function* () {
    const key = store.entry(watcherThreadKey(shift), Schema.String);
    const stored = Option.getOrNull(yield* key.get);
    const tended = yield* Effect.promise(() => tendShiftThread({ t3cli, log: (line) => console.error(line) }, {
      shift: { name: shift.name, holder: shift.holder, date: shift.date }, at: shift.at, project: shift.project,
      model: { instanceId: shift.instanceId, model: shift.model }, storedThread: stored,
    }));
    if (tended.keep !== null) yield* key.set(tended.keep);
    return { kind: tended.kind, text: tended.text };
  });

workflow("cf-watcher", { version: 2, payload: Tick, triggers: [every("20 minutes")] },
  Effect.fn(function* () {
    const shift = yield* openShift;
    const tended = yield* step.try("thread", { returns: Tended }, tendThread(shift));
    if (tended.outcome === "failed") return yield* stop(`cannot tend the watcher thread: ${tail(tended.reason, 300)}`);
    if (tended.value.kind === "skipped" || tended.value.kind === "failed") return yield* stop(tended.value.text);
    return tended.value.text;
  }));
