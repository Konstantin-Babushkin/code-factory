// cf-watcher: the clock of the watcher role (L63, amended by L64). Every 20 min a tick reads the shift (config/watcher.json,
// the override `cf/shift/watcher` in the store); when `cron` holds it, the tick finds the shift's one thread (its id is
// `cf/watcher/thread/<shift>/<date>`) and starts, wakes or leaves it (cf-watcher@2). The agent in that thread plays
// `.ai_skills/watcher/SKILL.md` for the whole shift and the human chats with it there. The decisions (shiftAt,
// threadAction, the messages) are pure and live in lib/policy.ts; the tick body is lib/watcher-tick.ts and the thread I/O
// lib/watcher-thread.ts (both run on fakes in t3/tests); this file only wires them to T3. Its own file so a deploy and reload are independent of cf.ts and cf-watch.ts (see cf-watch.ts for why
// each top-level file loads lib/ dynamically).
//
// A tick that does nothing ends `stopped`, never `skipped`, so the runs stay visible in `t3 workflow list`: no open
// shift, a busy thread (no wake piles up behind a turn), a thread that cannot be read, a failed thread call. The tick
// never runs an agent and never waits for the watcher's turn; a run ends as data, never pauses for a person.
// cf-watcher@1 (one agent per tick, L63) keeps its body, without the trigger, until its last run has ended.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const policyModule = (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const { WATCHER_AGENT_TIMEOUT, cut, tail, watcherBrief } = policyModule;
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const watchModule = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
const WATCHER_THREAD = fileURLToPath(new URL("./lib/watcher-thread.ts", import.meta.url));
const threadModule =
  (await import(`./lib/watcher-thread.ts?v=${statSync(WATCHER_THREAD).mtimeMs}`)) as typeof import("./lib/watcher-thread.ts");
const WATCHER_TICK = fileURLToPath(new URL("./lib/watcher-tick.ts", import.meta.url));
const { createWatcherTick } =
  (await import(`./lib/watcher-tick.ts?v=${statSync(WATCHER_TICK).mtimeMs}`)) as typeof import("./lib/watcher-tick.ts");
const ENGINE_T3 = fileURLToPath(new URL("./lib/ports/engine-t3.ts", import.meta.url));
const { createT3Engine } =
  (await import(`./lib/ports/engine-t3.ts?v=${statSync(ENGINE_T3).mtimeMs}`)) as typeof import("./lib/ports/engine-t3.ts");
const T3CLI = fileURLToPath(new URL("./lib/ports/t3cli.ts", import.meta.url));
const { createT3Cli } = (await import(`./lib/ports/t3cli.ts?v=${statSync(T3CLI).mtimeMs}`)) as typeof import("./lib/ports/t3cli.ts");
const HOST_PORT = fileURLToPath(new URL("./lib/ports/host.ts", import.meta.url));
const { createHost } = (await import(`./lib/ports/host.ts?v=${statSync(HOST_PORT).mtimeMs}`)) as typeof import("./lib/ports/host.ts");

const { workflow, agent, stop, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));
const host = createHost({ log: (line) => console.error(line) });
const t3cli = createT3Cli({ cwd: DIR, log: (line) => console.error(line) });

const Shift = Schema.Struct({
  name: Schema.String, holder: Schema.String, date: Schema.String, at: Schema.String,
  project: Schema.String, instanceId: Schema.String, model: Schema.String,
});

const t3Engine = createT3Engine({ T3, Effect, Option, Schema });
const tick = createWatcherTick({
  engine: t3Engine.engine,
  schemas: {
    found: Schema.Struct({ shift: Schema.NullOr(Shift), problem: Schema.NullOr(Schema.String) }),
    tended: Schema.Struct({ kind: Schema.String, text: Schema.String }),
    override: Schema.Struct({ until: Schema.optional(Schema.String), holder: Schema.String }),
    string: Schema.String,
  },
  policy: policyModule,
  watch: watchModule,
  thread: threadModule,
  host,
  t3cli,
  configDir: `${DIR}config`,
  now: () => new Date(),
  log: (line) => console.error(line),
});

// cf-watcher@1: one agent per tick. Live runs of it end within WATCHER_AGENT_TIMEOUT; delete this body after that.
workflow("cf-watcher", { version: 1, payload: Tick },
  Effect.fn(function* () {
    const shift = yield* t3Engine.effectOf(tick.openShift);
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

workflow("cf-watcher", { version: 2, payload: Tick, triggers: [every("20 minutes")] },
  Effect.fn(function* () {
    return yield* t3Engine.effectOf(tick.body);
  }));
