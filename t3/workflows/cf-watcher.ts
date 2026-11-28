// cf-watcher: the clock of the watcher role (L63). Every 20 min a tick reads the shift (config/watcher.json, the override
// `cf/shift/watcher` in the store); when `cron` holds it, one agent plays `.ai_skills/watcher/SKILL.md`. The decisions
// (shiftAt, the brief) are pure and live in lib/policy.ts; this file only wires them. Its own file so a deploy and reload
// are independent of cf.ts and cf-watch.ts (see cf-watch.ts for why each top-level file loads lib/ dynamically).
//
// A tick without an open shift ends `stopped`, never `skipped`, so the runs stay visible in `t3 workflow list`. The agent
// has 15 min, less than the interval: a run ends before the next tick, and the body has no sleep or wait. A failed agent
// ends the run as data (`stopped` with the reason); the run never pauses for a person.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const { NO_OPEN_SHIFT, WATCHER_AGENT_TIMEOUT, cut, isCronShift, shiftAt, tail, watcherBrief, watcherSettings } =
  (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const { alertSettings, homeRepo } = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
const HOST_PORT = fileURLToPath(new URL("./lib/ports/host.ts", import.meta.url));
const { createHost } = (await import(`./lib/ports/host.ts?v=${statSync(HOST_PORT).mtimeMs}`)) as typeof import("./lib/ports/host.ts");

const { workflow, step, agent, stop, store, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));
const host = createHost({ log: (line) => console.error(line) });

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

workflow("cf-watcher", { version: 1, payload: Tick, triggers: [every("20 minutes")] },
  Effect.fn(function* () {
    // step.try: an override entry that does not fit its schema fails the read; the tick ends instead of pausing.
    const read = yield* step.try("shift", { returns: Found }, readShift);
    if (read.outcome === "failed") return yield* stop(`cannot read the shift: ${tail(read.reason, 300)}`);
    if (read.value.problem !== null) return yield* stop(`cannot read the shift: ${tail(read.value.problem, 300)}`);
    const shift = read.value.shift;
    if (shift === null) return yield* stop(NO_OPEN_SHIFT);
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
