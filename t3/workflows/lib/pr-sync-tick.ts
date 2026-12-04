// The body of a cf-pr-sync tick on the engine port (L81), so the fake engine can run it: one `sync` step that finds the open PR review
// questions of live cf runs, reads their PRs (at most `prSyncMaxReads` a tick) and withdraws the question of a PR that is merged or
// closed on GitHub, so the run polls at once instead of after the gate's 2 hours. cf-pr-sync.ts wires it to T3. A tick with nothing
// to report ends `skipped`; one that cannot work ends `stopped`; it never pauses for a person. Policy and watch come in as arguments
// (a static runtime import of a lib file would be served from the T3 module cache, see watch.ts).
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { GitHubPort } from "./ports/github.ts";
import type { HostPort } from "./ports/host.ts";
import type { T3CliPort } from "./ports/t3cli.ts";
import type * as PolicyModule from "./policy.ts";
import type * as WatchModule from "./watch.ts";

export type PrSyncSchemas = { readonly lines: Sch<ReadonlyArray<string>> };

export type PrSyncDeps = {
  readonly engine: Engine;
  readonly schemas: PrSyncSchemas;
  readonly policy: typeof PolicyModule;
  readonly watch: typeof WatchModule;
  readonly host: HostPort;
  readonly t3cli: Pick<T3CliPort, "openQuestions" | "withdrawQuestion">;
  readonly github: Pick<GitHubPort, "readPr">;
  // `config/` next to the workflow files: alerts.json, repos/.
  readonly configDir: string;
  readonly now: () => Date;
};

export type PrSyncTick = {
  readonly body: () => Flow<ReadonlyArray<string>>;
};

const WITHDRAW_REASON = "PR is no longer open on GitHub (cf-pr-sync)";

export const createPrSyncTick = (deps: PrSyncDeps): PrSyncTick => {
  const { engine, policy, watch, host, t3cli, github } = deps;

  // Every decision branch is logged; the lines returned are the ones worth a run in the list (a withdrawal, something that failed).
  const sync = function* (): Flow<ReadonlyArray<string>> {
    const report: string[] = [];
    const say = function* (line: string, isNoteworthy: boolean): Flow<void> {
      yield* engine.logInfo(`cf-pr-sync: ${line}`);
      if (isNoteworthy) report.push(line);
    };
    const alerts = host.configJson(deps.configDir, "alerts.json");
    const settings = watch.prSyncSettings(alerts.ok ? alerts.value : null);
    if (settings.rejected.length > 0) yield* say(`alerts.json ${settings.rejected.join(", ")} rejected; defaults in use`, true);

    const asked = yield* engine.promise(() => t3cli.openQuestions());
    if (!asked.ok) {
      yield* say(`cannot list the open questions: ${policy.tail(asked.reason, 200)}`, true);
      return report;
    }
    const repos = host.repoConfigs(`${deps.configDir}/repos`);
    if (!repos.ok) {
      yield* say(`cannot read the repo configs: ${policy.tail(repos.reason, 200)}`, true);
      return report;
    }
    const projectOf = new Map(repos.value.flatMap((r) => (typeof r.raw.project === "string" ? [[r.repo, r.raw.project] as const] : [])));
    const runs = yield* engine.runs("cf");
    const window = policy.readWindow(policy.reviewQuestions(asked.questions, runs), settings.maxReads, Math.floor(deps.now().getTime() / 60000));
    for (const q of window.deferred) yield* say(`deferred ${q.name} of ${q.runId} (${q.url}): over ${settings.maxReads} PR reads this tick`, true);

    const reads: { question: PolicyModule.ReviewQuestion; state: PolicyModule.SyncState }[] = [];
    for (const q of window.read) {
      const project = projectOf.get(q.repo);
      if (project === undefined) {
        yield* say(`read failed ${q.url} (${q.runId} ${q.name}): config/repos/${q.repo}.json has no project; left alone`, true);
        reads.push({ question: q, state: "unknown" });
        continue;
      }
      const read = yield* engine.promise(() => github.readPr({ project, url: q.url }));
      if (read.kind !== "read") {
        yield* say(`read failed ${q.url} (${q.runId} ${q.name}): ${policy.prFailureText(read)}; left alone`, true);
        reads.push({ question: q, state: "unknown" });
        continue;
      }
      if (read.pr.state === "open") yield* say(`skipped open ${q.url} (${q.runId} ${q.name})`, false);
      reads.push({ question: q, state: read.pr.state });
    }

    for (const q of policy.syncWithdrawals(reads)) {
      const state = reads.find((r) => r.question === q)?.state;
      const done = yield* engine.promise(() => t3cli.withdrawQuestion(q.runId, q.name, WITHDRAW_REASON));
      yield* say(done.ok ? `withdrawn ${q.name} of ${q.runId}: ${q.url} is ${state} on GitHub` : `withdraw failed ${q.name} of ${q.runId} (${q.url} is ${state}): ${policy.tail(done.reason, 200)}`, true);
    }
    return report;
  };

  const body = function* (): Flow<ReadonlyArray<string>> {
    const done = yield* engine.stepTry("sync", deps.schemas.lines, sync);
    if (done.outcome === "failed") return yield* engine.stop(`cannot sync: ${policy.tail(done.reason, 300)}`);
    if (done.value.length === 0) return yield* engine.skip("nothing to sync");
    return done.value;
  };

  return { body };
};
