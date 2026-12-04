// cf-tg: the chat bridge between the operator's Telegram and the watcher's shift thread (L68). Every minute a tick runs one cycle of
// about 50 s: it long-polls its own bot (`getUpdates`, timeout up to 50 s), queues the operator's messages, hands them one at a time to the
// shift's thread (the same thread cf-watcher keeps, `cf/watcher/thread/<shift>/<date>`; none open: the day's thread is started, under the lease it shares with cf-watcher, L69), repeats
// "typing" every 4 s while one waits, and sends the turn's final reply back as a reply to the message. The decisions are pure
// (lib/tg.ts, policy.ts `chatShift`); the cycle is lib/chat-cycle.ts and the tick body lib/chat-tick.ts (both run on fakes in
// t3/tests); this file only wires them to T3. Its own file so a deploy and reload are independent of the others (see cf-watch.ts for why
// each top-level file loads lib/ dynamically). The bridge is off until alerts.json has `telegramChatTokenFile`, `chatId` and
// `telegramOperatorId`; cf-watch alerts once on that, and until then a tick ends `skipped` (out of `t3 workflow list`), as does a tick whose cycle ran and did nothing (nothing accepted, dropped, sent or replied), while a tick that did something ends completed with its summary, and a broken config, a failed poll or a held lease end it `stopped`.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const load = async <M>(file: string): Promise<M> => {
  const path = fileURLToPath(new URL(`./lib/${file}`, import.meta.url));
  return (await import(`${path}?v=${statSync(path).mtimeMs}`)) as M;
};
const policyModule = await load<typeof import("./lib/policy.ts")>("policy.ts");
const watchModule = await load<typeof import("./lib/watch.ts")>("watch.ts");
const tgModule = await load<typeof import("./lib/tg.ts")>("tg.ts");
const threadModule = await load<typeof import("./lib/watcher-thread.ts")>("watcher-thread.ts");
const { createChatTick } = await load<typeof import("./lib/chat-tick.ts")>("chat-tick.ts");
const { textDigest } = await load<typeof import("./lib/chat-digest.ts")>("chat-digest.ts");
const { createT3Engine } = await load<typeof import("./lib/ports/engine-t3.ts")>("ports/engine-t3.ts");
const { createT3Cli } = await load<typeof import("./lib/ports/t3cli.ts")>("ports/t3cli.ts");
const { createHost } = await load<typeof import("./lib/ports/host.ts")>("ports/host.ts");
const { createTelegram } = await load<typeof import("./lib/ports/telegram.ts")>("ports/telegram.ts");

const { workflow, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));
const log = (line: string): void => console.error(line);
const host = createHost({ log });
const t3cli = createT3Cli({ cwd: DIR, log, timeoutMs: tgModule.CALL_MS });

const Item = Schema.Struct({
  updateId: Schema.Number, messageId: Schema.Number, receivedAt: Schema.String, text: Schema.String,
  phase: Schema.Literals(["queued", "awaiting-turn", "replying"]),
  threadId: Schema.NullOr(Schema.String), baselineRunId: Schema.NullOr(Schema.String), sentAt: Schema.NullOr(Schema.String),
  answer: Schema.NullOr(Schema.String), attempts: Schema.Number, lastError: Schema.NullOr(Schema.String),
});

const t3Engine = createT3Engine({ T3, Effect, Option, Schema });
const tick = createChatTick({
  engine: t3Engine.engine,
  schemas: {
    cycled: Schema.Struct({ kind: Schema.Literals(["ran", "idle", "off", "broken", "poll-failed", "busy"]), text: Schema.String }),
    state: Schema.Struct({ offset: Schema.NullOr(Schema.Number), queue: Schema.Array(Item) }),
    log: Schema.Array(Schema.Struct({
      at: Schema.String, item: Schema.String, action: Schema.String, outcome: Schema.String, source: Schema.Literals(["telegram"]),
    })),
    override: Schema.Struct({ until: Schema.optional(Schema.String), holder: Schema.String }),
    string: Schema.String,
    lease: Schema.Struct({ holder: Schema.String, until: Schema.String }),
  },
  policy: policyModule,
  watch: watchModule,
  tg: tgModule,
  thread: threadModule,
  host,
  t3cli,
  telegramFor: (tokenFile) => createTelegram({ tokenFile, log, callTimeoutMs: tgModule.CALL_MS }),
  configDir: `${DIR}config`,
  now: () => Date.now(),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  digest: textDigest,
  newHolder: () => crypto.randomUUID(),
});

workflow("cf-tg", { version: 1, payload: Tick, triggers: [every("1 minute")] },
  Effect.fn(function* () {
    return yield* t3Engine.effectOf(tick.body);
  }));
