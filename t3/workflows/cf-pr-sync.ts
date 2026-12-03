// cf-pr-sync (L81): every 5 min (alerts.json `prSyncEvery`, read when this file loads) find the cf runs waiting at the PR review gate
// (`human-<k>`) whose PR is already merged or closed on GitHub and withdraw that question, so the run polls at once and ends "merged on
// GitHub" / "PR closed on GitHub" instead of after the gate's 2-hour timeout. Only merged or closed ends a wait; an open PR, a PR
// that cannot be read and a failed withdraw leave the run alone. The decisions are pure (lib/policy.ts `reviewQuestions`, `readWindow`,
// `syncWithdrawals`; lib/watch.ts `prSyncSettings`); the tick body is lib/pr-sync-tick.ts on the engine port (run on fakes in t3/tests);
// this file only wires it to T3. Its own file so a deploy and reload are independent of the others (see cf-watch.ts for why each
// top-level file loads lib/ dynamically). A tick with nothing to report ends `skipped`, a broken one `stopped`; it never pauses.
// The cf@8 and cf@9 bodies are not touched: the run only sees its ask end without an answer.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const load = async <M>(file: string): Promise<M> => {
  const path = fileURLToPath(new URL(`./lib/${file}`, import.meta.url));
  return (await import(`${path}?v=${statSync(path).mtimeMs}`)) as M;
};
const policyModule = await load<typeof import("./lib/policy.ts")>("policy.ts");
const watchModule = await load<typeof import("./lib/watch.ts")>("watch.ts");
const { createPrSyncTick } = await load<typeof import("./lib/pr-sync-tick.ts")>("pr-sync-tick.ts");
const { createT3Engine } = await load<typeof import("./lib/ports/engine-t3.ts")>("ports/engine-t3.ts");
const { createT3Cli } = await load<typeof import("./lib/ports/t3cli.ts")>("ports/t3cli.ts");
const { createHost } = await load<typeof import("./lib/ports/host.ts")>("ports/host.ts");
const { createGitHub } = await load<typeof import("./lib/ports/github.ts")>("ports/github.ts");

const { workflow, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));
const log = (line: string): void => console.error(line);
const host = createHost({ log });
const t3cli = createT3Cli({ cwd: DIR, log });

const alerts = host.configJson(`${DIR}config`, "alerts.json");
const settings = watchModule.prSyncSettings(alerts.ok ? alerts.value : null);

const t3Engine = createT3Engine({ T3, Effect, Option, Schema });
const github = createGitHub({
  policy: policyModule, effects: t3Engine.pullRequests, engine: t3Engine.engine, schemas: { void: Schema.Void, mergeVerdict: Schema.Struct({ kind: Schema.Literals(["merged", "conflict", "failed"]), reason: Schema.String }) },
});
const tick = createPrSyncTick({
  engine: t3Engine.engine,
  schemas: { lines: Schema.Array(Schema.String) },
  policy: policyModule,
  watch: watchModule,
  host,
  t3cli,
  github,
  configDir: `${DIR}config`,
  now: () => new Date(),
});

workflow("cf-pr-sync", { version: 1, payload: Tick, triggers: [every(settings.every)] },
  Effect.fn(function* () {
    return yield* t3Engine.effectOf(tick.body);
  }));
