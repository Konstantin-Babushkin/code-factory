// code-factory on T3 workflows: cf@6, cf@7 and cf@8, one body in lib/pipeline.ts; this file only wires it (real engine, real I/O)
// and registers all three. cf@8 (L62) merges in one step; cf@7 (L61 task 3) starts the product's Compose stack before the acceptance agent for a repo that
// switches `runtime` on, and checks the product running on the merged base after every merge path (L61 task 4); with the switch
// off it runs as cf@6. cf@2 to cf@5 were removed once no run of them was unfinished
// (cf-ports tasks 1 and 3b, L59). Design, plan, status: docs/design/t3-workflows.md.
// Operator guide: docs/guides/t3-workflows.md. Deployed to ~/.t3/workflows by `make t3.deploy`.
//
//   slot → discuss ⟲ spec gate → plan ⟲ plan gate → implement
//     → cycle [rebase → verify(+e2e) → red check ⟲ fix → review ⟲ fix → acceptance ⟲ fix]
//     → draft PR → YOLO: ready → checks wait → merge | fix round | human gate → live test → revert + hold
//                  or human gate: merge | changes (ask or GitHub "changes requested") | close
//
// Also here: cf-debt (debt feeder). cf-watch (alerts and reminders) is cf-watch.ts.
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Policy is loaded with the file's mtime in the URL: a static import is cached by the T3 loader and
// a lib/ change would need a server restart. `make t3.deploy` stamps cf.ts so the loader re-runs it.
const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const policyModule = (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const { isLiveStatus, tail } = policyModule;
const BUDGET = fileURLToPath(new URL("./lib/budget.ts", import.meta.url));
const budgetModule = (await import(`./lib/budget.ts?v=${statSync(BUDGET).mtimeMs}`)) as typeof import("./lib/budget.ts");

const DEBT = fileURLToPath(new URL("./lib/debt.ts", import.meta.url));
const { debtRunState, debtTitle, debtToStart } = (await import(`./lib/debt.ts?v=${statSync(DEBT).mtimeMs}`)) as typeof import("./lib/debt.ts");
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const watchModule = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
// The spend composition gets the budget and watch modules and the transcripts port as arguments, so one reload covers all of them.
const SPEND = fileURLToPath(new URL("./lib/spend.ts", import.meta.url));
const { readSpend, spendSettings } =
  (await import(`./lib/spend.ts?v=${statSync(SPEND).mtimeMs}`)) as typeof import("./lib/spend.ts");
const TRANSCRIPTS = fileURLToPath(new URL("./lib/ports/transcripts.ts", import.meta.url));
const { CLAUDE_PROJECTS, createTranscripts } =
  (await import(`./lib/ports/transcripts.ts?v=${statSync(TRANSCRIPTS).mtimeMs}`)) as typeof import("./lib/ports/transcripts.ts");
const transcripts = createTranscripts(budgetModule.taskDirId);
const PIPELINE = fileURLToPath(new URL("./lib/pipeline.ts", import.meta.url));
const { createPipeline } = (await import(`./lib/pipeline.ts?v=${statSync(PIPELINE).mtimeMs}`)) as typeof import("./lib/pipeline.ts");
const REPO_OPS = fileURLToPath(new URL("./lib/repo-ops.ts", import.meta.url));
const { createRepoOps } =
  (await import(`./lib/repo-ops.ts?v=${statSync(REPO_OPS).mtimeMs}`)) as typeof import("./lib/repo-ops.ts");
const HOST_PORT = fileURLToPath(new URL("./lib/ports/host.ts", import.meta.url));
const { createHost } =
  (await import(`./lib/ports/host.ts?v=${statSync(HOST_PORT).mtimeMs}`)) as typeof import("./lib/ports/host.ts");
const SHELL = fileURLToPath(new URL("./lib/ports/shell.ts", import.meta.url));
const { createShell } = (await import(`./lib/ports/shell.ts?v=${statSync(SHELL).mtimeMs}`)) as typeof import("./lib/ports/shell.ts");
const GIT_PORT = fileURLToPath(new URL("./lib/ports/git.ts", import.meta.url));
const { createGitPort } =
  (await import(`./lib/ports/git.ts?v=${statSync(GIT_PORT).mtimeMs}`)) as typeof import("./lib/ports/git.ts");
const GITHUB_PORT = fileURLToPath(new URL("./lib/ports/github.ts", import.meta.url));
const { createGitHub } =
  (await import(`./lib/ports/github.ts?v=${statSync(GITHUB_PORT).mtimeMs}`)) as typeof import("./lib/ports/github.ts");
const RUNTIME_PORT = fileURLToPath(new URL("./lib/ports/runtime.ts", import.meta.url));
const { createRuntime, execDocker } =
  (await import(`./lib/ports/runtime.ts?v=${statSync(RUNTIME_PORT).mtimeMs}`)) as typeof import("./lib/ports/runtime.ts");
const ENGINE_T3 = fileURLToPath(new URL("./lib/ports/engine-t3.ts", import.meta.url));
const { createT3Engine } =
  (await import(`./lib/ports/engine-t3.ts?v=${statSync(ENGINE_T3).mtimeMs}`)) as typeof import("./lib/ports/engine-t3.ts");

const { workflow, step, skip, runs, start, every, Tick } = T3;

const DIR = fileURLToPath(new URL(".", import.meta.url));

// ---------- schemas ----------

const ModelRef = Schema.Struct({ instanceId: Schema.String, model: Schema.String });

const repoFields = {
  project: Schema.String,
  baseRef: Schema.String,
  verifyCommand: Schema.String,
  e2eCommand: Schema.NullOr(Schema.String),
  implementer: ModelRef,
  reviewer: ModelRef,
  specGate: Schema.Literals(["human", "auto"]),
  planGate: Schema.Literals(["human", "auto", "none"]),
  autoGateMaxAmbiguity: Schema.Number,
  acceptance: Schema.Boolean,
  maxVerifyFixes: Schema.Number,
  maxReviewRounds: Schema.Number,
  maxHumanRounds: Schema.Number,
  maxRunning: Schema.Number,
  wipReviewCap: Schema.Number,
  mergeMethod: Schema.Literals(["squash", "merge", "rebase"]),
};
// The optional fields of the repo config of every live version (yolo, postMerge, budgetUsd, testCommand).
const optionalRepoFields = {
  yolo: Schema.optional(Schema.Boolean),
  testCommand: Schema.optional(Schema.NullOr(Schema.String)),
  postMerge: Schema.optional(Schema.Struct({
    command: Schema.optional(Schema.NullOr(Schema.String)),
    timeoutMinutes: Schema.optional(Schema.Number),
  })),
  budgetUsd: Schema.optional(Schema.Struct({
    perTask: Schema.optional(Schema.NullOr(Schema.Number)),
    perDay: Schema.optional(Schema.NullOr(Schema.Number)),
  })),
};
const RepoConfigV3 = Schema.Struct({ ...repoFields, ...optionalRepoFields });
// cf@7 adds the `runtime` block (L61). `readiness` is any text here so an unknown value reaches policy.runtimeConfig, which
// names it; a payload that fails to decode would only say that something is wrong.
const RuntimeBlock = Schema.Struct({
  enabled: Schema.optional(Schema.Boolean),
  composeFiles: Schema.optional(Schema.Array(Schema.String)),
  profile: Schema.optional(Schema.NullOr(Schema.String)),
  envFile: Schema.optional(Schema.NullOr(Schema.String)),
  service: Schema.optional(Schema.String),
  readiness: Schema.optional(Schema.String),
  startTimeoutMinutes: Schema.optional(Schema.Number),
  stopTimeoutMinutes: Schema.optional(Schema.Number),
  baseline: Schema.optional(Schema.Array(Schema.String)),
});
const RepoConfigV7 = Schema.Struct({ ...repoFields, ...optionalRepoFields, runtime: Schema.optional(RuntimeBlock) });

// The payload carries the full repo config, so a run keeps the settings it started with.
const taskFields = {
  repo: Schema.String,
  id: Schema.optional(Schema.String), // allocated from the store when missing
  title: Schema.String,
  brief: Schema.String,
  source: Schema.optional(Schema.String), // "debt:<path>" for fed tasks
};
const TaskV3 = Schema.Struct({ ...taskFields, config: RepoConfigV3 });
const TaskV7 = Schema.Struct({ ...taskFields, config: RepoConfigV7 });
type TaskT = typeof TaskV7.Type;
type Cfg = typeof RepoConfigV7.Type;

const Spec = Schema.Struct({
  goal: Schema.String,
  acceptance: Schema.Array(Schema.String),
  ambiguity: Schema.Number,
  questions: Schema.Array(Schema.String),
  e2e: Schema.String,
  kind: Schema.optional(Schema.Literals(["fix", "change"])),
});
const Plan = Schema.Struct({
  steps: Schema.Array(Schema.String),
  files: Schema.Array(Schema.String),
  risks: Schema.Array(Schema.String),
  ambiguity: Schema.Number,
});
const Handoff = Schema.Struct({
  worktreePath: Schema.String,
  branch: Schema.String,
  commit: Schema.String,
  summary: Schema.String,
});
const Rebase = Schema.Struct({ ok: Schema.Boolean, onto: Schema.String, detail: Schema.String });
const Check = Schema.Struct({ ok: Schema.Boolean, reason: Schema.String, head: Schema.String, tail: Schema.String });
const Review = Schema.Struct({
  verdict: Schema.Literals(["approve", "changes"]),
  goalMet: Schema.Boolean,
  issues: Schema.Array(Schema.String),
});
const Acceptance = Schema.Struct({
  passed: Schema.Boolean,
  results: Schema.Array(Schema.Struct({ criterion: Schema.String, met: Schema.Boolean, evidence: Schema.String })),
});
const Pr = Schema.Struct({ url: Schema.String, created: Schema.Boolean });
const Pushed = Schema.Struct({ at: Schema.String, log: Schema.String });
const PrPoll = Schema.Struct({ state: Schema.String, changesRequested: Schema.NullOr(Schema.String) });
const Prompts = Schema.Record(Schema.String, Schema.String);
const Live = Schema.Struct({ ok: Schema.Boolean, head: Schema.String, tail: Schema.String });
const RedCheck = Schema.Struct({
  files: Schema.Array(Schema.Struct({
    path: Schema.String, isNew: Schema.Boolean, outcome: Schema.Literals(["fails", "passes", "errors", "unrunnable", "missing-dependency"]),
  })),
});
const RuntimeSetup = Schema.Struct({
  projectDir: Schema.String,
  composeFiles: Schema.Array(Schema.String),
  profile: Schema.NullOr(Schema.String),
  envFile: Schema.NullOr(Schema.String),
});
const RuntimePlan = Schema.Struct({
  outcome: Schema.Literals(["ready", "failed", "unavailable", "refused", "invalid"]),
  project: Schema.String,
  detail: Schema.String,
  conflicts: Schema.Array(Schema.String),
});
const RuntimeStart = Schema.Struct({
  commit: Schema.String,
  project: Schema.String,
  setup: RuntimeSetup,
  outcome: Schema.Literals(["started", "failed", "timedOut", "unavailable", "refused", "joinFailed"]),
  detail: Schema.String,
  logTail: Schema.String,
  services: Schema.Array(Schema.Struct({ name: Schema.String, dnsName: Schema.String, containerPorts: Schema.Array(Schema.Number) })),
  brief: Schema.String,
});
const RuntimeStop = Schema.Struct({
  project: Schema.String,
  outcome: Schema.Literals(["stopped", "failed", "unavailable", "refused"]),
  detail: Schema.String,
  accept: Schema.NullOr(Acceptance),
});
const PostBase = Schema.Struct({
  outcome: Schema.Literals(["ready", "no-live-root", "not-on-base", "worktree-failed"]),
  tip: Schema.String,
  mergeCommit: Schema.String,
  dir: Schema.String,
  detail: Schema.String,
});
const LiveReport = Schema.Struct({
  isLive: Schema.Struct({ met: Schema.Boolean, evidence: Schema.String }),
  criteria: Schema.Array(Schema.Struct({ criterion: Schema.String, isUserVisible: Schema.Boolean, met: Schema.Boolean, evidence: Schema.String })),
  baseline: Schema.Array(Schema.Struct({ check: Schema.String, met: Schema.Boolean, evidence: Schema.String })),
});
const PostStop = Schema.Struct({
  project: Schema.String,
  outcome: Schema.Literals(["stopped", "failed", "unavailable", "refused"]),
  detail: Schema.String,
  report: Schema.NullOr(LiveReport),
  failure: Schema.String,
});
const BudgetCheck = Schema.Struct({
  taskUsd: Schema.Number,
  dayUsd: Schema.Number,
  verdict: Schema.Literals(["ok", "stop-task", "pause-day"]),
  note: Schema.String,
});
const Hold = Schema.Struct({
  since: Schema.String,
  reason: Schema.String,
  pr: Schema.NullOr(Schema.String),
  revertPr: Schema.NullOr(Schema.String),
  runId: Schema.NullOr(Schema.String),
});

const host = createHost({ log: (line) => console.error(line) });
const shell = createShell({ policy: policyModule, serverPath: host.env("PATH") ?? undefined });
const git = createGitPort({ log: (line) => console.error(line) });
const runtime = createRuntime({ policy: policyModule, host, runner: execDocker, log: (line) => console.error(line) });
const loadRepos = Effect.sync(() => {
  const read = host.repoConfigs(`${DIR}config/repos/`);
  if (!read.ok) throw new Error(read.reason);
  return read.value;
});

const RunIds = Schema.Array(Schema.String);
// Live cf runs (anything not ended), used to drop slots held by runs that are gone.
const liveCfRuns = Effect.map(runs({ workflow: "cf" }), (rs) =>
  new Set(rs.filter((r) => isLiveStatus(r.status)).map((r) => r.id)));

const cfAsks = { spec: "Spec needs a decision", plan: "Plan needs a decision", review: "Draft PR ready for review", failure: "An agent step failed" };

// ---------- cf@6 and cf@7: lib/pipeline.ts on the real engine ----------

const MergeVerdict = Schema.Struct({ kind: Schema.Literals(["merged", "conflict", "failed"]), reason: Schema.String });
const PauseRecord = Schema.Struct({ until: Schema.String, reason: Schema.String });
const t3Engine = createT3Engine({ T3, Effect, Option, Schema });
const github = createGitHub({
  policy: policyModule, effects: t3Engine.pullRequests, engine: t3Engine.engine, schemas: { void: Schema.Void, string: Schema.String, mergeVerdict: MergeVerdict },
});
const repoOps = createRepoOps({ policy: policyModule, git, shell, github, host });
// One body for every live version; `version` is the only switch inside it (cf@7 adds the runtime check).
const pipelineFor = (version: number) => createPipeline({
  version,
  engine: t3Engine.engine,
  schemas: {
    string: Schema.String, stringOrNull: Schema.NullOr(Schema.String), number: Schema.Number, boolean: Schema.Boolean,
    void: Schema.Void, spec: Spec, plan: Plan, handoff: Handoff, rebase: Rebase, check: Check, review: Review,
    acceptance: Acceptance, pr: Pr, pushed: Pushed, prPoll: PrPoll, prompts: Prompts, live: Live, budgetCheck: BudgetCheck,
    runIds: RunIds, pause: PauseRecord, hold: Hold, redCheck: RedCheck,
    runtimePlan: RuntimePlan, runtimeStart: RuntimeStart, runtimeStop: RuntimeStop,
    postBase: PostBase, postStop: PostStop, liveReport: LiveReport,
  },
  policy: policyModule,
  budget: budgetModule,
  clock: { now: Date.now },
  pause: (seconds) => new Promise((resolve) => { setTimeout(resolve, seconds * 1000); }),
  prompts: {
    load: async () => {
      const read = host.prompts(`${DIR}prompts/`);
      if (!read.ok) throw new Error(read.reason);
      return read.value;
    },
  },
  git: repoOps.git,
  github,
  runtime,
  spend: {
    read: async (id, limits, now) => {
      const { timeZone, prices } = spendSettings(budgetModule, watchModule, host, `${DIR}config`);
      const isDayNeeded = limits.perDay !== null;
      const spend = readSpend(budgetModule, transcripts, { root: CLAUDE_PROJECTS, now, timeZone, prices, taskIds: [id], isDayNeeded });
      return { taskUsd: spend.tasks[id] ?? 0, dayUsd: isDayNeeded ? spend.dayUsd : 0, timeZone, unknownModels: spend.unknownModels };
    },
  },
});
type CfPipeline = ReturnType<typeof pipelineFor>;
const bodyOf = (pipeline: CfPipeline) => Effect.fn(function* (task: TaskT, run: { readonly id: string }) {
  return yield* t3Engine.effectOf(() => pipeline.body(task, run));
});
const endOf = (pipeline: CfPipeline) => (task: TaskT, end: { readonly id: string; readonly outcome: string }) =>
  t3Engine.effectOf(() => pipeline.onEnd(task, end));

// The version stays a literal in the `workflow(` call: live-check reads the expected name@version from the source.
// cf@6 keeps its payload and its steps while runs of it are unfinished (`cf ls`).
const cf6 = pipelineFor(6);
workflow("cf", { version: 6, payload: TaskV3, asks: cfAsks, onEnd: endOf(cf6) }, bodyOf(cf6));
// cf@7 keeps `yolo-merge-state-<k>` and its legacy state-JSON reader while runs of it are unfinished (`cf ls`).
const cf7 = pipelineFor(7);
workflow("cf", { version: 7, payload: TaskV7, asks: cfAsks, onEnd: endOf(cf7) }, bodyOf(cf7));
// `cf` is the version-8 definition: new runs, also the fed ones, start on v8. A refused merge is read inside `yolo-merge-<k>` (L62).
const cf8 = pipelineFor(8);
const cf = workflow("cf", { version: 8, payload: TaskV7, asks: cfAsks, onEnd: endOf(cf8) }, bodyOf(cf8));

// ---------- cf-debt: debt feeder ----------
// For each repo with debt.enabled: one cf run per item file under debt.dir at origin/<base>, while
// fewer than debt.maxQueued fed runs are live, best-ranked first (Severity, Effort, filed date, path;
// debt.prefer: "effort" swaps the first two). The run key makes each item start at most once.

const DebtCfg = Schema.Struct({
  enabled: Schema.Boolean, dir: Schema.String, maxQueued: Schema.Number,
  prefer: Schema.optional(Schema.Literals(["severity", "effort"])),
});
type DebtCfgT = typeof DebtCfg.Type;
const decodeDebtCfg = Schema.decodeUnknownSync(DebtCfg);
const readDebtCfg = (raw: unknown): { readonly ok: true; readonly debt: DebtCfgT } | { readonly ok: false; readonly reason: string } => {
  try {
    return { ok: true, debt: decodeDebtCfg(raw) };
  } catch (error) {
    return { ok: false, reason: tail(error instanceof Error ? error.message : String(error), 200) };
  }
};

const debtOnce = Effect.gen(function* () {
  const started: string[] = [];
  const live = yield* liveCfRuns;
  const all = yield* runs({ workflow: "cf" });
  for (const { repo, raw } of yield* loadRepos) {
    if (raw.debt === undefined) continue;
    const decoded = readDebtCfg(raw.debt);
    if (!decoded.ok) {
      yield* Effect.logWarning(`debt feed skipped: ${repo}: bad debt config: ${decoded.reason}`);
      continue;
    }
    const debt = decoded.debt;
    if (!debt.enabled) continue;
    const { debt: _d, ...config } = raw;
    const cfgv = config as unknown as Cfg;
    const fetched = yield* Effect.promise(() => git.fetchBase(cfgv.project, cfgv.baseRef));
    if (!fetched.ok) {
      yield* Effect.logWarning(`debt feed skipped: ${repo}: fetch of ${cfgv.baseRef} failed: ${tail(fetched.reason, 200)}`);
      continue;
    }
    const listed = yield* Effect.promise(() => git.listFiles(cfgv.project, `origin/${cfgv.baseRef}`, debt.dir));
    if (!listed.ok) {
      yield* Effect.logWarning(`debt feed skipped: ${repo}: listing ${debt.dir} failed: ${tail(listed.reason, 200)}`);
      continue;
    }
    const files = listed.files.filter((f) => f.endsWith(".md")).sort();
    const keyOf = (f: string) => `cf/${repo}/debt/${f}/`;
    const { queued, startedKeys } = debtRunState(all, live, repo);
    const texts = new Map<string, string>();
    for (const f of files.filter((f) => !startedKeys.has(keyOf(f)))) {
      const shown = yield* Effect.promise(() => git.showFile(cfgv.project, `origin/${cfgv.baseRef}`, f));
      if (shown.ok) texts.set(f, shown.text);
      else yield* Effect.logWarning(`debt item skipped: ${f}: ${tail(shown.reason, 200)}`);
    }
    for (const f of debtToStart({ files, texts, startedKeys, keyOf, queued, maxQueued: debt.maxQueued, prefer: debt.prefer })) {
      const key = keyOf(f);
      const body = texts.get(f) ?? "";
      yield* start(cf, {
        repo, title: debtTitle(f, body), source: `debt:${f}`, config: cfgv,
        brief: `Fix this tech-debt item (${f}). Remove the file in the same change once it is resolved.\n\n${body}`,
      }, { key });
      started.push(`${repo}: ${f}`);
    }
  }
  return started;
});

workflow("cf-debt", { version: 1, payload: Tick, triggers: [every("1 hour")] },
  Effect.fn(function* () {
    const started = yield* step("feed", { returns: Schema.Array(Schema.String) }, debtOnce);
    if (started.length === 0) return yield* skip("nothing to feed");
    return started;
  }));
