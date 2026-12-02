// The body of a cf-watcher tick on the engine port (L63, L64), so the fake engine can run it: the `shift` step (which shift
// does `cron` hold now), then the one `thread` step (wake or leave the shift's thread; a start goes through the leased `startShiftThread` it shares with cf-tg, L69). cf-watcher.ts
// wires it to T3. A tick that does nothing ends `stopped`, never `skipped`, so the runs stay visible in `t3 workflow list`; it never pauses for a person. Policy comes in as an argument
// (a static runtime import of a lib file would be served from the T3 module cache, see watch.ts).
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { HostPort } from "./ports/host.ts";
import type { T3CliPort } from "./ports/t3cli.ts";
import type * as PolicyModule from "./policy.ts";
import type { Lease } from "./policy.ts";
import type * as WatchModule from "./watch.ts";
import type * as ThreadModule from "./watcher-thread.ts";

export type WatcherShift = {
  readonly name: string;
  readonly holder: string;
  readonly date: string;
  readonly at: string;
  readonly project: string;
  readonly instanceId: string;
  readonly model: string;
};
// What the `shift` step found: the shift cron holds (null when none), or what is wrong with its config. A config problem is
// data, not a throw: a tick must never pause.
export type FoundShift = { readonly shift: WatcherShift | null; readonly problem: string | null };
// What the `thread` step did, as policy's `ShiftThreadOutcome` says it without the store id.
export type TendedThread = { readonly kind: string; readonly text: string };
export type ShiftOverrideEntry = { readonly until?: string; readonly holder: string };

export type WatcherTickSchemas = {
  readonly found: Sch<FoundShift>;
  readonly tended: Sch<TendedThread>;
  readonly override: Sch<ShiftOverrideEntry>;
  readonly string: Sch<string>;
  readonly lease: Sch<Lease>;
};

export type WatcherTickDeps = {
  readonly engine: Engine;
  readonly schemas: WatcherTickSchemas;
  readonly policy: typeof PolicyModule;
  readonly watch: typeof WatchModule;
  readonly thread: typeof ThreadModule;
  readonly host: HostPort;
  readonly t3cli: Pick<T3CliPort, "startThread" | "showThread" | "sendThread">;
  // `config/` next to the workflow files: alerts.json, watcher.json, repos/.
  readonly configDir: string;
  readonly now: () => Date;
  readonly log: (line: string) => void;
};

export type WatcherTick = {
  // cf-watcher@2.
  readonly body: () => Flow<string>;
};

const problem = (reason: string): FoundShift => ({ shift: null, problem: reason });

export const createWatcherTick = (deps: WatcherTickDeps): WatcherTick => {
  const { engine, schemas, policy, watch, host } = deps;
  const overrideEntry = engine.store.entry("cf/shift/watcher", schemas.override);

  const readShift = function* (): Flow<FoundShift> {
    const alerts = host.configJson(deps.configDir, "alerts.json");
    if (!alerts.ok) return problem(alerts.reason);
    const file = host.configJson(deps.configDir, "watcher.json");
    if (!file.ok) return problem(file.reason);
    const settings = policy.watcherSettings(file.value);
    if (!settings.ok) return problem(settings.reason);
    const now = deps.now();
    const stored = yield* overrideEntry.get;
    const override = stored === null ? null : { until: stored.until ?? null, holder: stored.holder };
    const shift = policy.shiftAt(now, { timeZone: watch.alertSettings(alerts.value).timezone, shifts: settings.value.shifts }, override);
    if (shift === null || !policy.isCronShift(shift)) {
      yield* engine.logInfo(`cf-watcher: ${shift === null ? "no shift" : `shift ${shift.name} held by ${shift.holder}`} at ${now.toISOString()}; the clock does not act`);
      return { shift: null, problem: null };
    }
    const repos = host.repoConfigs(`${deps.configDir}/repos`);
    if (!repos.ok) return problem(repos.reason);
    const raw = repos.value.find((r) => r.repo === "code-factory")?.raw;
    const home = raw === undefined ? null : watch.homeRepo(raw);
    if (home === null) return problem("config/repos/code-factory.json has no project; the watcher needs the code-factory checkout");
    yield* engine.logInfo(`cf-watcher: shift ${shift.name} ${shift.date} held by cron at ${now.toISOString()}`);
    return { shift: { ...shift, at: now.toISOString(), project: home.project, ...settings.value.model }, problem: null };
  };

  const openShift = function* (): Flow<WatcherShift> {
    // stepTry: an override entry that does not fit its schema fails the read; the tick ends instead of pausing.
    const read = yield* engine.stepTry("shift", schemas.found, readShift);
    if (read.outcome === "failed") return yield* engine.stop(`cannot read the shift: ${policy.tail(read.reason, 300)}`);
    if (read.value.problem !== null) return yield* engine.stop(`cannot read the shift: ${policy.tail(read.value.problem, 300)}`);
    if (read.value.shift === null) return yield* engine.stop(policy.NO_OPEN_SHIFT);
    return read.value.shift;
  };

  // Everything that touches the shift's thread is this one step: the key is read first, and a start goes through the leased
  // `startShiftThread` that re-reads it, so a replay of a step that did not finish never starts a second thread for the shift, and nor
  // does a cf-tg cycle starting one at the same time (L69).
  const tendThread = (shift: WatcherShift) => function* (): Flow<TendedThread> {
    const key = engine.store.entry(policy.watcherThreadKey(shift), schemas.string);
    const stored = yield* key.get;
    const where = `shift ${shift.name} ${shift.date}`;
    const tended = yield* engine.promise(() => deps.thread.tendShiftThread({ t3cli: deps.t3cli, log: deps.log, policy }, {
      shift: { name: shift.name, holder: shift.holder, date: shift.date }, at: shift.at, storedThread: stored,
    }));
    if (tended.kind !== "must-start") return { kind: tended.kind, text: tended.text };
    const started = yield* deps.thread.startShiftThread({ engine, policy, t3cli: deps.t3cli, schemas, now: () => deps.now().getTime() }, {
      shift: { name: shift.name, holder: shift.holder, date: shift.date }, holder: "cf-watcher", seen: stored, at: shift.at,
      project: shift.project, model: { instanceId: shift.instanceId, model: shift.model },
    });
    if (started.kind === "started") {
      const verb = tended.isRestart ? "restarted" : "started";
      return { kind: verb, text: `${verb} thread ${started.threadId} for ${where}` };
    }
    if (started.kind === "already-started") return { kind: "busy", text: `thread ${started.threadId} of ${where} was started by cf-tg meanwhile; no wake sent` };
    if (started.kind === "leased") return { kind: "skipped", text: `${started.holder} is starting the thread of ${where} (lease until ${started.until}); none started here` };
    return { kind: "failed", text: `cannot start the thread of ${where}: ${policy.tail(started.reason, 200)}` };
  };

  const body = function* (): Flow<string> {
    const shift = yield* openShift();
    const tended = yield* engine.stepTry("thread", schemas.tended, tendThread(shift));
    if (tended.outcome === "failed") return yield* engine.stop(`cannot tend the watcher thread: ${policy.tail(tended.reason, 300)}`);
    if (tended.value.kind === "skipped" || tended.value.kind === "failed") return yield* engine.stop(tended.value.text);
    return tended.value.text;
  };

  return { body };
};
