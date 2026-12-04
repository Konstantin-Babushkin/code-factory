// The body of a cf-tg tick on the engine port (L68), so the fake engine can run it: one `cycle` step that reads the config and
// runs lib/chat-cycle.ts for about 50 s. cf-tg.ts wires it to T3 (`every("1 minute")`: a cycle is shorter than the interval, so two
// cycles never overlap; measured on T3 0.1.12, a step longer than the interval does overlap the next tick). A tick that
// does nothing ends with the reason, never `paused`. A tick that finds the bridge off (a key is unset, a state that does not change
// and that cf-watch alerts on once) ends `skipped`, and so does one whose cycle ran and did nothing (nothing accepted, dropped, sent to the
// thread or replied; the summary is its reason), so the 1440 runs a day stay out of `t3 workflow list`; a tick that did something ends completed with
// its summary; the failure of one cycle
// (Telegram down, a bad config file, another cycle's lease) ends `stopped`, so it stays visible and is data for the next tick. Policy, tg and the thread module come in as arguments (a static
// runtime import of a lib file would be served from the T3 module cache, see watch.ts).
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { HostPort } from "./ports/host.ts";
import type { T3CliPort } from "./ports/t3cli.ts";
import type { TelegramPort } from "./ports/telegram.ts";
import type * as PolicyModule from "./policy.ts";
import type * as TgModule from "./tg.ts";
import type * as ThreadModule from "./watcher-thread.ts";
import type * as WatchModule from "./watch.ts";
import { runCycle, type ChatConfig, type ChatCycleSchemas, type CycleReport } from "./chat-cycle.ts";

// What the `cycle` step ended as: `ran` (the cycle ran to its end and did something), `off` (a key is unset: the bridge is off; also a cycle that ran to its end and did nothing, so the tick ends `skipped` and the stored shape of the step stays as it was), `broken` (a config file
// is wrong), `poll-failed` (Telegram refused or did not answer the last poll), `busy` (another cycle holds the lease).
export type CycledChat = { readonly kind: "ran" | "off" | "broken" | "poll-failed" | "busy"; readonly text: string };

export type ChatTickSchemas = ChatCycleSchemas & { readonly cycled: Sch<CycledChat> };

export type ChatTickDeps = {
  readonly engine: Engine;
  readonly schemas: ChatTickSchemas;
  readonly policy: typeof PolicyModule;
  readonly watch: typeof WatchModule;
  readonly tg: typeof TgModule;
  readonly thread: typeof ThreadModule;
  readonly host: HostPort;
  readonly t3cli: Pick<T3CliPort, "startThread" | "showThread" | "sendThread">;
  // The bot port for a token file (the file is read at every call, never kept).
  readonly telegramFor: (tokenFile: string) => TelegramPort;
  // `config/` next to the workflow files: alerts.json, watcher.json, repos/.
  readonly configDir: string;
  readonly now: () => number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly digest: (text: string) => string;
  readonly newHolder: () => string;
};

export type ChatTick = {
  // cf-tg@1.
  readonly body: () => Flow<string>;
};

type ConfigRead = { readonly ok: true; readonly config: ChatConfig } | { readonly ok: false; readonly ended: CycledChat };

export const summaryOf = (r: CycleReport): string =>
  `${r.polls} polls, ${r.accepted} accepted, ${r.dropped} dropped, ${r.delivered} sent to the thread, ${r.replied} replied`;

export const isIdle = (r: CycleReport): boolean => r.accepted === 0 && r.dropped === 0 && r.delivered === 0 && r.replied === 0;

export const createChatTick = (deps: ChatTickDeps): ChatTick => {
  const { engine, policy, watch, tg, host } = deps;

  const broken = (reason: string): ConfigRead => ({ ok: false, ended: { kind: "broken", text: `cannot read the config: ${policy.tail(reason, 300)}` } });

  const readConfig = (): ConfigRead => {
    const alerts = host.configJson(deps.configDir, "alerts.json");
    if (!alerts.ok) return broken(alerts.reason);
    const chat = tg.chatSettings(alerts.value);
    if (!chat.ok) return { ok: false, ended: { kind: "off", text: `chat bridge off: ${chat.missing.join(", ")} not set in alerts.json` } };
    const file = host.configJson(deps.configDir, "watcher.json");
    if (!file.ok) return broken(file.reason);
    const settings = policy.watcherSettings(file.value);
    if (!settings.ok) return broken(settings.reason);
    const repos = host.repoConfigs(`${deps.configDir}/repos`);
    if (!repos.ok) return broken(repos.reason);
    const raw = repos.value.find((r) => r.repo === "code-factory")?.raw;
    const home = raw === undefined ? null : watch.homeRepo(raw);
    if (home === null) return broken("config/repos/code-factory.json has no project; the watcher needs the code-factory checkout");
    return {
      ok: true,
      config: { chat: chat.value, schedule: { timeZone: watch.alertSettings(alerts.value).timezone, shifts: settings.value.shifts }, project: home.project, model: settings.value.model },
    };
  };

  const cycle = function* (): Flow<CycledChat> {
    const read = readConfig();
    if (!read.ok) return read.ended;
    const report = yield* runCycle({
      engine, schemas: deps.schemas, policy, tg, thread: deps.thread, telegram: deps.telegramFor(read.config.chat.tokenFile), t3cli: deps.t3cli,
      now: deps.now, sleep: deps.sleep, digest: deps.digest, newHolder: deps.newHolder,
    }, read.config);
    if (report.busyUntil !== null) return { kind: "busy", text: `another cf-tg cycle is running (lease until ${report.busyUntil})` };
    const summary = summaryOf(report);
    if (report.pollFailure === null) return { kind: isIdle(report) ? "off" : "ran", text: summary };
    return { kind: "poll-failed", text: `${policy.tail(report.pollFailure, 200)}; ${summary}` };
  };

  const body = function* (): Flow<string> {
    // stepTry: a state entry that does not fit its schema, or a store that fails, ends the tick instead of pausing it.
    const cycled = yield* engine.stepTry("cycle", deps.schemas.cycled, cycle);
    if (cycled.outcome === "failed") return yield* engine.stop(`cf-tg cycle failed: ${policy.tail(cycled.reason, 300)}`);
    if (cycled.value.kind === "off") return yield* engine.skip(cycled.value.text);
    if (cycled.value.kind !== "ran") return yield* engine.stop(cycled.value.text);
    return cycled.value.text;
  };

  return { body };
};
