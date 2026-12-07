// The cf pipeline (cf-ports task 3, L59): blocks, body and end hook of the task conveyor, written against the
// engine port (ports/engine.ts) and plain typed dependencies. It reads no T3 global and imports nothing at
// runtime (no node:*, no other lib module): cf.ts builds the real engine and the I/O helpers, the tests build a
// fake engine and a fake world. policy.ts and budget.ts come in as arguments so a hot reload of either reaches
// this file (a static import would be served from the T3 module cache).
//
// This is the body of cf@8 to cf@11, the registered versions (L59, L60, L61, L62, L72, L75, L83, L84): `d.version` is the only switch inside it.
// cf@11 runs every step with external I/O that can throw as `stepTry` (`guarded`): an idempotent one retries with backoff, then every one asks a
// person (retry / stop) like a failed agent step, and the ask frees the run's slot when it holds one; cf@8 to cf@10 keep the plain `step`.
// cf@10 adds the steps `walkthrough-check-<k>`, `walkthrough-<k>`, `walkthrough-render-<k>-<a>` and `walkthrough-skip-<k>` before a
// `human-<k>` ask whose head commit has no page yet (`walkthrough`); cf@8 and cf@9 have none of them.
// cf@9 adds the steps `slot-release-<ask>-<k>` and `slot-<ask>-<k>-<i>` around the spec gate, the plan gate and the failed-step ask
// (`askPerson`), unless the repo config sets `holdSlotWhenBlocked`; cf@8 has none of them. Do not rename, reorder or re-type a
// step of a version that still has runs (`cf ls`); change the body only under a new version. Its step `red-check-<c>-<r>-<i>`
// follows verify: the test files the branch added or changed run on the base's code, and a spec of `kind: fix`
// needs one that fails there, else the cycle sends it back like a failed verify.
// The runtime path (L61 task 3) adds steps only for a repo whose config switches `runtime` on: orphans after the
// start slot, then around each acceptance round plan → lock (only for a setup that cannot run beside another) → start →
// agent → stop. With the switch off the run has none of those steps.
// The merge is one step `yolo-merge-<k>` (L62): the refusal is read inside it.
// Runtime on (L61 task 4): after every merge path (the YOLO merge, a person's `merge`, a merge seen on GitHub) the
// post-merge check (`pm-*` steps) runs the product on the tip of the base and ends pass, broken (revert PR + hold) or
// cannot-judge (hold only); it replaces `yolo-live` on that path.
//
//   slot → discuss ⟲ spec gate → plan ⟲ plan gate → implement
//     → cycle [rebase → verify(+e2e) → red check ⟲ fix → review ⟲ fix → acceptance ⟲ fix]
//     → draft PR → YOLO: ready → checks wait → merge | fix round | human gate → live test → revert + hold
//                  or human gate: [walkthrough page, cf@10] merge | changes (ask or GitHub "changes requested") | close
import type { AgentOptions, AgentTry, Answer, AskOptions, Eff, Engine, Flow, ModelRef, PullRequestRef, Sch, Thread } from "./ports/engine.ts";
import type { GitHubPort } from "./ports/github.ts";
import type { ProductRuntimePort } from "./ports/runtime.ts";
import type * as BudgetModule from "./budget.ts";
import type * as PolicyModule from "./policy.ts";

// ---------- data the pipeline reads and produces ----------

export type GateKind = "human" | "auto" | "none";
// The `runtime` block of a repo config as the payload carries it; policy.runtimeConfig judges it.
export type RuntimeBlock = {
  readonly enabled?: boolean;
  readonly composeFiles?: ReadonlyArray<string>;
  readonly profile?: string | null;
  readonly envFile?: string | null;
  readonly service?: string;
  readonly readiness?: string;
  readonly startTimeoutMinutes?: number;
  readonly stopTimeoutMinutes?: number;
  readonly baseline?: ReadonlyArray<string>;
};
export type Cfg = {
  readonly project: string;
  readonly baseRef: string;
  readonly verifyCommand: string;
  readonly e2eCommand: string | null;
  readonly implementer: ModelRef;
  readonly reviewer: ModelRef;
  readonly specGate: "human" | "auto";
  readonly planGate: GateKind;
  readonly autoGateMaxAmbiguity: number;
  readonly acceptance: boolean;
  readonly maxVerifyFixes: number;
  readonly maxReviewRounds: number;
  readonly maxHumanRounds: number;
  readonly maxRunning: number;
  readonly wipReviewCap: number;
  // cf@9 (L75): true keeps the run slot while the run waits on a person at the spec gate, the plan gate or a failed-step ask.
  readonly holdSlotWhenBlocked?: boolean;
  readonly mergeMethod: "squash" | "merge" | "rebase";
  readonly yolo?: boolean;
  // cf@10 (L83): the model that writes the walkthrough page data; missing = the implementer's.
  readonly walkthrough?: ModelRef;
  // Runs one test file of the red check; `{{file}}` is its quoted path. null: the built-in runner of the file's kind.
  readonly testCommand?: string | null;
  readonly postMerge?: { readonly command?: string | null; readonly timeoutMinutes?: number };
  readonly budgetUsd?: { readonly perTask?: number | null; readonly perDay?: number | null };
  // L61: start the product's Compose stack before the acceptance agent.
  readonly runtime?: RuntimeBlock;
};
export type Task = {
  readonly repo: string;
  readonly id?: string;
  readonly title: string;
  readonly brief: string;
  readonly source?: string;
  readonly config: Cfg;
};
export type Spec = {
  readonly goal: string;
  readonly acceptance: ReadonlyArray<string>;
  readonly ambiguity: number;
  readonly questions: ReadonlyArray<string>;
  readonly e2e: string;
  // Missing (a spec of an older journal) = "change".
  readonly kind?: PolicyModule.SpecKind;
};
export type Plan = {
  readonly steps: ReadonlyArray<string>;
  readonly files: ReadonlyArray<string>;
  readonly risks: ReadonlyArray<string>;
  readonly ambiguity: number;
};
export type Handoff = { readonly worktreePath: string; readonly branch: string; readonly commit: string; readonly summary: string };
export type Rebase = { readonly ok: boolean; readonly onto: string; readonly detail: string };
export type Check = { readonly ok: boolean; readonly reason: string; readonly head: string; readonly tail: string };
export type Review = { readonly verdict: "approve" | "changes"; readonly goalMet: boolean; readonly issues: ReadonlyArray<string> };
export type Acceptance = {
  readonly passed: boolean;
  readonly results: ReadonlyArray<{ readonly criterion: string; readonly met: boolean; readonly evidence: string }>;
};
export type Pr = { readonly url: string; readonly created: boolean };
export type Pushed = { readonly at: string; readonly log: string };
export type PrPoll = { readonly state: string; readonly changesRequested: string | null };
export type RedCheck = { readonly files: ReadonlyArray<PolicyModule.RedCheckFile> };
export type Live = { readonly ok: boolean; readonly head: string; readonly tail: string };
export type BudgetCheck = {
  readonly taskUsd: number;
  readonly dayUsd: number;
  readonly verdict: "ok" | "stop-task" | "pause-day";
  readonly note: string;
};
export type PauseRecord = { readonly until: string; readonly reason: string };
export type Prompts = { readonly [name: string]: string };
export type RuntimeSetup = PolicyModule.RuntimeSetup;
// The plan of a runtime round: the project name, and what the setup at this commit needs (journaled by `rt-plan-*`).
export type RuntimePlan = {
  readonly outcome: "ready" | "failed" | "unavailable" | "refused" | "invalid";
  readonly project: string;
  // Redacted.
  readonly detail: string;
  // Each setting that defeats project-name isolation; empty: the run takes no lock.
  readonly conflicts: ReadonlyArray<string>;
};
// A start of the stack (journaled by `rt-start-*`): what was started, from where, and how it ended. Every text is redacted.
export type RuntimeStart = {
  readonly commit: string;
  readonly project: string;
  readonly setup: RuntimeSetup;
  readonly outcome: "started" | "failed" | "timedOut" | "unavailable" | "refused" | "joinFailed";
  readonly detail: string;
  readonly logTail: string;
  readonly services: ReadonlyArray<PolicyModule.StartedService>;
  // The acceptance agent's brief, redacted as a whole; empty unless the stack started.
  readonly brief: string;
};
// The stop after the verdict (journaled by `rt-stop-*`), with the agent's verdict as cf writes it down: redacted.
export type RuntimeStop = {
  readonly project: string;
  readonly outcome: "stopped" | "failed" | "unavailable" | "refused";
  readonly detail: string;
  readonly accept: Acceptance | null;
};
// The merged base put in front of the post-merge check (journaled by `pm-base`): the tip of origin/<base> at that moment, the PR's
// merge commit, and the host-visible worktree of the tip. `dir` is empty unless the outcome is `ready`.
export type PostBase = {
  readonly outcome: PolicyModule.PostBaseOutcome;
  readonly tip: string;
  readonly mergeCommit: string;
  readonly dir: string;
  readonly detail: string;
};
// The stop after the live check (journaled by `pm-stop`) with what the agent said, as cf writes it down: redacted.
export type PostStop = {
  readonly project: string;
  readonly outcome: "stopped" | "failed" | "unavailable" | "refused";
  readonly detail: string;
  readonly report: PolicyModule.LiveReport | null;
  readonly failure: string;
};
// The step `walkthrough-check-<k>`: whether to build a page for this head, the PR's number, and why not.
export type WalkthroughPlan = { readonly build: boolean; readonly prNumber: number; readonly reason: string };
// The step `walkthrough-render-<k>-<a>`: the problems `render.py` found, for the agent.
export type WalkthroughRender = { readonly ok: boolean; readonly reason: string };
// The walkthrough's I/O (L83; lib/walkthrough-ops.ts). Failures are values, except `reset`, which throws.
export type WalkthroughOps = {
  readonly skillPath: string;
  dataPath(project: string, prNumber: number): string;
  // null: git could not tell.
  isIgnored(args: { project: string; prNumber: number }): Promise<boolean | null>;
  // Removes the page's old diff and html, so a rebuild starts from the PR's current diff and a failed one leaves no stale page.
  reset(args: { project: string; prNumber: number }): Promise<void>;
  render(args: { worktree: string; project: string; prNumber: number }): Promise<{ ok: true } | { ok: false; reason: string }>;
  pageUrl(project: string, prNumber: number): string;
};
export type RunResult = { readonly pr: string; readonly outcome: string; readonly changes: number; readonly commit?: string };

// The result schema of every step, built where the T3 globals are (cf.ts) and passed through untouched.
export type StepSchemas = {
  readonly string: Sch<string>;
  readonly stringOrNull: Sch<string | null>;
  readonly number: Sch<number>;
  readonly boolean: Sch<boolean>;
  readonly void: Sch<void>;
  readonly spec: Sch<Spec>;
  readonly plan: Sch<Plan>;
  readonly handoff: Sch<Handoff>;
  readonly rebase: Sch<Rebase>;
  readonly check: Sch<Check>;
  readonly review: Sch<Review>;
  readonly acceptance: Sch<Acceptance>;
  readonly pr: Sch<Pr>;
  readonly pushed: Sch<Pushed>;
  readonly prPoll: Sch<PrPoll>;
  readonly prompts: Sch<Prompts>;
  readonly live: Sch<Live>;
  readonly redCheck: Sch<RedCheck>;
  readonly runtimePlan: Sch<RuntimePlan>;
  readonly runtimeStart: Sch<RuntimeStart>;
  readonly runtimeStop: Sch<RuntimeStop>;
  readonly postBase: Sch<PostBase>;
  readonly postStop: Sch<PostStop>;
  readonly liveReport: Sch<PolicyModule.LiveReport>;
  readonly walkthroughPlan: Sch<WalkthroughPlan>;
  readonly walkthroughRender: Sch<WalkthroughRender>;
  readonly budgetCheck: Sch<BudgetCheck>;
  readonly runIds: Sch<ReadonlyArray<string>>;
  readonly pause: Sch<PauseRecord>;
  readonly hold: Sch<PolicyModule.Hold>;
};

// ---------- dependencies: the I/O the body still needs, grouped by concern ----------
// Promise-returning and typed; later cf-ports tasks replace each group by a port with a contract.

export type GitOps = {
  rebase(worktree: string, baseRef: string): Promise<Rebase>;
  // The commit the worktree's HEAD is at; null when git cannot tell.
  head(worktree: string): Promise<string | null>;
  verify(worktree: string, baseRef: string, command: string): Promise<Check>;
  e2e(worktree: string, command: string | null): Promise<Check>;
  // The test files the branch added or changed against origin/<base>, each run on the base's code (a temporary
  // worktree of origin/<base> with only those files copied in); what each did there.
  redCheck(args: { worktree: string; project: string; baseRef: string; runId: string; testCommand: string | null }): Promise<RedCheck>;
  push(worktree: string, branch: string): Promise<Pushed>;
  // The post-merge command in a fresh detached worktree of origin/<base>, removed again.
  live(args: { project: string; baseRef: string; runId: string; command: string; timeoutMinutes: number }): Promise<Live>;
  // The merged base now: fetch, the tip of origin/<base>, the PR's merge commit required to be on it, a detached worktree of the
  // tip under CF_LIVE_ROOT. Every way it cannot is the outcome, never a throw.
  prepareBase(args: { project: string; baseRef: string; runId: string; mergeCommit: string | null }): Promise<PostBase>;
  commandIn(args: { dir: string; command: string; timeoutMinutes: number }): Promise<Live>;
  // Removes the merged base's worktree; "" when it is gone, else why not.
  dropBase(args: { project: string; runId: string }): Promise<string>;
  revertByGit(args: { project: string; baseRef: string; runId: string; prUrl: string; id: string; title: string }): Promise<string>;
  // Removes the run's live-test worktrees and every worktree and branch whose ref starts with `branchPrefix`.
  cleanup(args: { project: string; runId: string; branchPrefix: string | null }): Promise<void>;
};
export type SpendReader = {
  read(taskId: string, limits: BudgetModule.Budget, now: number): Promise<{
    readonly taskUsd: number;
    readonly dayUsd: number;
    readonly timeZone: string;
    readonly unknownModels: ReadonlyArray<string>;
  }>;
};

export type RunThreads = { end(runId: string): Promise<{ readonly lines: ReadonlyArray<string> }> };

export type PipelineDeps = {
  readonly version: number;
  readonly engine: Engine;
  readonly schemas: StepSchemas;
  readonly policy: typeof PolicyModule;
  readonly budget: typeof BudgetModule;
  readonly clock: { now(): number };
  readonly pause: (seconds: number) => Promise<void>;
  readonly prompts: { load(): Promise<Prompts> };
  readonly git: GitOps;
  readonly github: GitHubPort;
  readonly runtime: ProductRuntimePort;
  readonly spend: SpendReader;
  readonly walkthrough: WalkthroughOps;
  // Ends the agent threads the run opened (L76). Never rejects: a failure is a line of the report.
  readonly threads: RunThreads;
};

export type Pipeline = {
  readonly body: (task: Task, run: { readonly id: string }) => Flow<RunResult>;
  readonly onEnd: (task: Task, end: { readonly id: string; readonly outcome: string }) => Flow<void>;
};

// What the log lines of a run name.
type RunName = { readonly id: string; readonly runId: string };
// `slot.isHeld` follows the run's running slot through the body (the body replays from the top, so it is always rebuilt the same way):
// a failed step frees a slot at its ask only if the run holds one (policy.releasesSlotAtAsk).
type Who = {
  label: string; id: string; budget: BudgetModule.Budget | null; task: Task; runId: string; slot: { isHeld: boolean };
};
type Ctx = {
  task: Task; cfg: Cfg; id: string; runId: string; who: Who; branch: string; spec: Spec; prompts: Prompts;
  // null: no runtime check in this run (the repo did not switch it on).
  runtime: PolicyModule.RuntimeSettings | null;
};

// `pm-base` tries the merged base this many times, waiting this long between tries (the revert-PR lookup waits the same way).
const POST_BASE_TRIES = 6;
const POST_BASE_PAUSE_SECONDS = 10;
// A render failure goes back to the agent, and into the journal, as its last this many characters (a traceback ends in the cause).
const WALKTHROUGH_REASON_CHARS = 2000;

// Step bodies made of one promise. Exported because the `engine` live scene (tests/live/engine-probe.ts) runs these very
// bodies on the real runtime. An Effect's own iterator is single-shot and not itself iterable there (T-0238): a body never
// `yield*`s `eff[Symbol.iterator]()`, it `yield*`s the effect, or goes through a generator of its own, as `flow` does.
export const createStepBodies = (e: Pick<Engine, "promise">) => {
  function* flow<A>(eff: Eff<A>): Flow<A> {
    return yield* eff;
  }
  // A step body that runs `run`.
  const io = <A>(run: () => Promise<A>) => (): Flow<A> => flow(e.promise(run));
  // A step body that runs `run` and then says a line about its result.
  const ioSaying = <A>(run: () => Promise<A>, say: (value: A) => Eff<void>) => function* (): Flow<A> {
    const value = yield* e.promise(run);
    yield* say(value);
    return value;
  };
  return { io, ioSaying };
};

export const createPipeline = (d: PipelineDeps): Pipeline => {
  const e = d.engine;
  const S = d.schemas;
  const P = d.policy;
  const B = d.budget;

  const { io, ioSaying } = createStepBodies(e);
  const specText = (s: Spec) => [`Goal: ${s.goal}`, "Acceptance:", P.bullets(s.acceptance), `E2E: ${s.e2e}`].join("\n");

  // ---------- store layout (all under cf/): ids counter, pause switch, per-repo slot sets, hold ----------

  const idCounter = e.store.entry("cf/next-id", S.number);
  const pauseEntry = e.store.entry("cf/pause", S.pause);
  const runningEntry = (repo: string) => e.store.entry(`cf/slots/${repo}/running`, S.runIds);
  // Run ids waiting for a running slot, in request order (L85).
  const queueEntry = (repo: string) => e.store.entry(`cf/slots/${repo}/queue`, S.runIds);
  // Queued runs that wait at their start slot, which the review cap holds (L85).
  const startersEntry = (repo: string) => e.store.entry(`cf/slots/${repo}/starters`, S.runIds);
  const reviewingEntry = (repo: string) => e.store.entry(`cf/slots/${repo}/reviewing`, S.runIds);
  const holdEntry = (repo: string) => e.store.entry(`cf/hold/${repo}`, S.hold);
  // The run id that holds the repo's runtime, "" when free (policy.runtimeLockDecision).
  const runtimeLockEntry = (repo: string) => e.store.entry(`cf/runtime-lock/${repo}`, S.string);
  const orEmpty = (cur: ReadonlyArray<string> | null): ReadonlyArray<string> => cur ?? [];
  const without = (id: string) => (cur: ReadonlyArray<string> | null) => P.withoutId(orEmpty(cur), id);

  function* allocateId(): Flow<string> {
    const next = yield* idCounter.update((cur) => (cur ?? P.FIRST_ID_COUNTER) + 1);
    return P.taskId((next ?? P.FIRST_ID_COUNTER + 1) - 1);
  }

  // Live cf runs (anything not ended, any version), used to drop slots held by runs that are gone.
  function* liveCfRuns(): Flow<ReadonlySet<string>> {
    const all = yield* e.runs("cf");
    return new Set(all.filter((r) => P.isLiveStatus(r.status)).map((r) => r.id));
  }

  // A run is queued the first time it asks and gets a slot only as the head of the queue with room (L85), then it leaves the
  // queue. Every write is one atomic `update` of one key, computed from the value it is handed: waiters run these steps at the
  // same moment (a signal wakes them all), so a read followed by a write of another key would lose a concurrent writer's change.
  // The queue only grows at its tail, so a run that is first in the queue it read is still the head. Whoever leaves the queue
  // with others behind signals, so the next head checks at once rather than at its timeout.
  function* tryAcquire(who: string, repo: string, runId: string, cfg: Cfg, checkReview: boolean): Flow<boolean> {
    const live = yield* liveCfRuns();
    const reviewing = orEmpty(yield* reviewingEntry(repo).get);
    const isHolding = orEmpty(yield* runningEntry(repo).get).includes(runId);
    // Only this run adds or removes its own place, so this read cannot go stale for the logs below.
    const wasQueued = orEmpty(yield* queueEntry(repo).get).includes(runId);
    if (checkReview && !isHolding) yield* startersEntry(repo).update((cur) => P.withId(orEmpty(cur), runId));
    const queue = orEmpty(yield* queueEntry(repo).update((cur) => isHolding ? orEmpty(cur) : P.joinSlotQueue(orEmpty(cur), live, runId)));
    const starters = orEmpty(yield* startersEntry(repo).get);
    const running = orEmpty(yield* runningEntry(repo).update((cur) =>
      P.slotHolders(orEmpty(cur), { queue, starters, live, runId, maxRunning: cfg.maxRunning, reviewing, wipReviewCap: cfg.wipReviewCap })));
    const isGranted = running.includes(runId);
    if (isGranted) {
      yield* queueEntry(repo).update(without(runId));
      yield* startersEntry(repo).update(without(runId));
      const left = P.withoutId(queue, runId).filter((x) => live.has(x));
      if (wasQueued) yield* e.logInfo(`${who} slot taken from the queue (run ${runId}), ${left.length} still waiting`);
      if (left.length > 0) yield* e.signalAll("cf-slot");
    } else if (!wasQueued) {
      yield* e.logInfo(`${who} queued for a slot (run ${runId}), place ${queue.indexOf(runId) + 1} of ${queue.length}`);
    }
    return isGranted;
  }

  function* releaseSlot(repo: string, runId: string): Flow<void> {
    yield* runningEntry(repo).update(without(runId));
    yield* e.signalAll("cf-slot");
  }
  function* markReviewing(repo: string, runId: string): Flow<void> {
    yield* reviewingEntry(repo).update((cur) => P.withId(orEmpty(cur), runId));
  }

  function* pauseMinutes(): Flow<number> {
    return P.pauseRemainingMinutes(yield* pauseEntry.get, d.clock.now());
  }
  function* setPause(minutes: number, reason: string): Flow<void> {
    yield* pauseEntry.set({ until: new Date(d.clock.now() + minutes * 60000).toISOString(), reason });
  }

  // Spend limits (L55): the task's and today's spend from the Claude transcripts. A day over its limit sets the
  // global pause until the next local midnight (an existing later pause stays).
  function* checkBudget(id: string, limits: BudgetModule.Budget): Flow<BudgetCheck> {
    const now = d.clock.now();
    const spend = yield* e.promise(() => d.spend.read(id, limits, now));
    const verdict = B.budgetVerdict(limits, spend.taskUsd, spend.dayUsd);
    if (verdict === "pause-day") {
      const until = B.nextLocalMidnight(now, spend.timeZone);
      const current = (yield* pauseEntry.get)?.until ?? null;
      if (B.laterPause(current, until) === until) {
        yield* pauseEntry.set({ until, reason: `${B.budgetPauseReason(spend.dayUsd, limits.perDay as number)}; until ${until}` });
      }
    }
    return { taskUsd: spend.taskUsd, dayUsd: spend.dayUsd, verdict, note: B.budgetNote(spend.unknownModels) };
  }

  // ---------- PR helpers (`ready` and `merge` re-run after a replay; GitHub refuses both a second time) ----------

  function* readyIfDraft(pr: PullRequestRef): Flow<void> {
    const r = yield* d.github.markReady(pr);
    if (r.kind !== "ready") throw new Error(`mark ready failed: ${P.prFailureText(r)}`);
  }
  function* mergeIfOpen(cfg: Cfg, pr: PullRequestRef): Flow<void> {
    const r = yield* d.github.mergeWithinStep(pr, cfg.mergeMethod);
    if (r.kind !== "merged") throw new Error(`merge failed: ${P.prFailureText(r)}`);
  }
  function* closePr(pr: PullRequestRef): Flow<void> {
    const r = yield* d.github.close(pr);
    if (r.kind !== "closed") throw new Error(`close failed: ${P.prFailureText(r)}`);
  }

  // ---------- body building blocks ----------

  // cf@4 (L57): while the pause is on, wait on `cf-pause` (at most PAUSE_RECHECK_MINUTES) and re-read it.
  // `cf unpause` signals every run waiting here, so a sleeping run goes on at once.
  function* awaitPauseEnd(n: string): Flow<void> {
    for (let i = 1; ; i++) {
      const left = yield* e.step(`${n}/pause-check-${i}`, S.number, pauseMinutes);
      if (left === 0) return;
      const isWoken = yield* e.wait(`${n}/pause-wait-${i}`, { channel: "cf-pause", timeout: `${P.pauseWaitMinutes(left)} minutes` });
      yield* e.logInfo(isWoken ? `${n}: pause wait woken by a signal, re-checking` : `${n}: pause wait timed out, re-checking`);
    }
  }

  // Before every attempt of an agent: the spend limit may stop the task, the pause switch holds it.
  function* gateAgent(who: Who, n: string): Flow<void> {
    const limits = who.budget;
    if (limits !== null) {
      const b = yield* guarded(who, `${n}/budget?`, S.budgetCheck, () => checkBudget(who.id, limits));
      if (b.verdict === "stop-task") return yield* e.stop(B.budgetStopReason(b.taskUsd, limits.perTask as number));
    }
    yield* awaitPauseEnd(n);
  }

  // An ask that waits on a person. cf@9 (L75), unless the repo sets `holdSlotWhenBlocked`, gives the run slot back for the
  // wait and takes it again (no review cap check, not counted as reviewing) when `isGoingOn` says the run goes on.
  // `tag` is unique per ask, so the slot steps are too.
  function* askPerson(
    who: Who, kind: PolicyModule.BlockedAsk, tag: string, name: string, options: AskOptions, isGoingOn: (answer: Answer) => boolean,
  ): Flow<Answer | null> {
    const { task, runId } = who;
    const holdSlotWhenBlocked = task.config.holdSlotWhenBlocked ?? false;
    if (!P.releasesSlotAtAsk({ version: d.version, holdSlotWhenBlocked, ask: kind, isSlotHeld: who.slot.isHeld })) return yield* e.ask(name, options);
    yield* e.step(`slot-release-${tag}`, S.void, function* () {
      yield* releaseSlot(task.repo, runId);
      yield* e.logInfo(`${who.id} slot released while waiting at the ${kind} ask ${name} (run ${runId})`);
    });
    who.slot.isHeld = false;
    const answer = yield* e.ask(name, options);
    if (answer !== null && isGoingOn(answer)) yield* acquire(who, tag, false, `after the ${kind} ask ${name}`);
    return answer;
  }

  // After a failed attempt: a usage limit becomes a global pause (the caller tries again); any other failure asks a
  // person (retry / stop) and stops the task on stop.
  function* settleFailure(who: Who, name: string, n: string, reason: string): Flow<void> {
    if (P.isUsageLimit(reason)) {
      yield* e.step(`${n}/limit`, S.void, () => setPause(60, `${who.label}: ${reason}`.slice(0, 300)));
      return;
    }
    const ans = yield* askPerson(who, "failure", `failed-${n}`, `${n}/failed`, {
      title: `${who.label}: agent step ${name} failed`,
      kind: "failure",
      choices: [{ value: "retry", description: "Run the step again" }, { value: "stop", description: "Stop the task" }],
      data: { reason },
      timeout: "3 days",
    }, (answer) => answer.choice !== "stop");
    if (ans === null || ans.choice === "stop") return yield* e.stop(`agent ${name} failed: ${reason}`);
  }

  // cf@11 (L84): a step with external I/O that failed after its retries (idempotent ones retry first, `once` ones never do) asks a
  // person (retry / stop), like a failed agent step. The ask frees the run's slot if it holds one (`askPerson`); a retry takes one
  // again, and the step runs again under the name `<step>#<n>`. Stop, or no answer in 3 days, ends the run.
  function* settleStepFailure(who: Who, name: string, n: string, reason: string): Flow<void> {
    yield* e.logInfo(`${who.id} step ${n} failed: ${P.cut(reason, 300)}`);
    const ans = yield* askPerson(who, "failure", `failed-${n}`, `${n}/failed`, {
      title: `${who.label}: step ${n} failed`,
      kind: "failure",
      choices: [{ value: "retry", description: "Run the step again" }, { value: "stop", description: "Stop the task" }],
      data: { reason },
      timeout: "3 days",
    }, (answer) => answer.choice !== "stop");
    if (ans === null || ans.choice === "stop") return yield* e.stop(`step ${name} failed: ${reason}`);
  }

  // Every step with external I/O goes through here. Before cf@11 it is a plain `e.step`, whose failure pauses the run at the
  // engine (nothing of cf runs, and the run keeps its slot). From cf@11 the step is `stepTry` (policy.stepClassOf says how it
  // retries); a name the table does not know is treated as `once`.
  function* guarded<A>(who: Who, name: string, returns: Sch<A>, body: () => Flow<A>): Flow<A> {
    if (!P.asksAtStepFailure(d.version)) return yield* e.step(name, returns, body);
    const cls = P.stepClassOf(name) ?? "once";
    if (cls === "plain") return yield* e.step(name, returns, body);
    const retry = P.stepRetryOf(cls);
    for (let a = 1; ; a++) {
      const n = a === 1 ? name : `${name}#${a}`;
      const res = yield* e.stepTry(n, returns, body, ...(retry === null ? [] : [{ retry }]));
      if (res.outcome === "done") return res.value;
      yield* settleStepFailure(who, name, n, res.reason);
    }
  }

  // Every agent call goes through here: honours the spend limits and the pause switch, turns a usage-limit
  // failure into a global pause + retry, and asks a person (retry / stop) on any other failure.
  function* runAgent<A>(who: Who, name: string, opts: AgentOptions<A>): Flow<{ value: A; thread: Thread }> {
    let current = opts;
    for (let a = 1; ; a++) {
      const n = a === 1 ? name : `${name}#${a}`;
      yield* gateAgent(who, n);
      const res = yield* e.agentTry(n, current);
      if (res.outcome === "done") return { value: res.value, thread: res.thread };
      // Continue the thread that failed rather than open a second one (a new worktree would clash).
      if (res.thread) current = { thread: res.thread, brief: opts.brief, returns: opts.returns, timeout: opts.timeout };
      yield* settleFailure(who, name, n, res.reason);
    }
  }

  // `taken` names the line said, inside the step that got the slot, when it does.
  function* acquire(who: Who, phase: string, checkReview: boolean, taken: string | null = null): Flow<void> {
    const { task, runId } = who;
    for (let i = 1; ; i++) {
      const got = yield* e.step(`slot-${phase}-${i}`, S.boolean, function* () {
        const isGot = yield* tryAcquire(task.id ?? task.title, task.repo, runId, task.config, checkReview);
        if (isGot && taken !== null) yield* e.logInfo(`${task.id ?? task.title} slot taken again (run ${runId}): ${taken}`);
        return isGot;
      });
      if (got) {
        who.slot.isHeld = true;
        return;
      }
      yield* e.wait(`slot-${phase}-${i}/wait`, { channel: "cf-slot", timeout: "10 minutes" });
    }
  }

  // A run does not take its start slot while the repo is held (a failed live test sets it).
  function* awaitHold(repo: string): Flow<void> {
    for (let i = 1; ; i++) {
      const isHeld = yield* e.step(`hold-check-${i}`, S.boolean, function* () {
        return P.isHeld(yield* holdEntry(repo).get);
      });
      if (!isHeld) return;
      yield* e.wait(`hold-check-${i}/wait`, { channel: "cf-hold", timeout: "10 minutes" });
    }
  }

  // A gate on a stage's output: auto passes when ambiguity is low and nothing is asked; otherwise a person
  // approves, answers (revise), or closes. Returns the final value and the answers given.
  function* gate<A extends { ambiguity: number; questions?: ReadonlyArray<string> }>(
    who: Who, stage: "spec" | "plan", mode: GateKind, maxAmbiguity: number,
    first: A, thread: Thread, returns: Sch<A>, show: (a: A) => string,
  ): Flow<{ value: A; answers: ReadonlyArray<string> }> {
    let value = first;
    const answers: string[] = [];
    for (let n = 1; n <= 5; n++) {
      if (P.gateDecision(mode, value.ambiguity, value.questions ?? [], maxAmbiguity) === "pass") return { value, answers };
      const ans = yield* askPerson(who, stage, `${stage}-${n}`, `${stage}-gate-${n}`, {
        title: `${who.label}: approve the ${stage}?`,
        kind: stage,
        choices: [
          { value: "approve", description: `Go on with this ${stage}` },
          { value: "revise", description: "Answer the questions / ask for changes", requireReason: true },
          { value: "close", description: "Drop the task" },
        ],
        data: { [stage]: value, text: show(value) },
        timeout: "7 days",
      }, (answer) => answer.choice !== "close");
      if (ans === null) return yield* e.stop(`${stage} gate: no answer in 7 days`);
      if (ans.choice === "approve") return { value, answers };
      if (ans.choice === "close") return yield* e.stop(`closed at the ${stage} gate: ${ans.reason ?? ""}`);
      answers.push(ans.reason ?? "");
      value = (yield* runAgent(who, `${stage}-revise-${n}`, {
        thread, returns, timeout: "1 hour",
        brief: `A human answered at the ${stage} gate:\n\n${ans.reason ?? ""}\n\nRevise the ${stage} and submit it again.`,
      })).value;
      mode = "auto"; // after a human answer, a clear revision passes without asking again
    }
    return yield* e.stop(`${stage} gate: no approval after 5 rounds`);
  }

  // The branch's test files run on the base. A fix with none failing there is a failed gate, so the cycle
  // hands it to the implementer like a failed verify (same cap); null = go on to the review.
  function* redCheck(ctx: Ctx, at: Handoff, k: string, head: string): Flow<Check | null> {
    const { cfg, spec } = ctx;
    const found = yield* guarded(ctx.who, `red-check-${k}`, S.redCheck, io(() => d.git.redCheck({
      worktree: at.worktreePath, project: cfg.project, baseRef: cfg.baseRef, runId: ctx.runId, testCommand: cfg.testCommand ?? null,
    })));
    const verdict = P.redCheckVerdict(spec.kind, found.files);
    const note = P.redCheckNote(cfg.baseRef, found.files);
    yield* e.logInfo(`${ctx.id} red-check-${k}: kind ${spec.kind ?? "change"}, ${verdict}\n${note}`);
    if (verdict === "pass") return null;
    const tail = [note, "", `This task is a fix (spec kind: fix). Add or change a test that FAILS on origin/${cfg.baseRef}'s code`,
      "and passes on this branch, so the bug cannot come back unnoticed."].join("\n");
    return { ok: false, reason: P.NO_RED_TEST_REASON, head, tail };
  }

  // ---------- runtime check (L61 task 3) ----------
  // Docker is touched only inside the steps below and in `onEnd`. The project name is a function of the run, so a replay
  // names the stack it already started, and a start that was journaled is never repeated. Every text cf writes here goes
  // through the port's `redact` inside the step that produces it, so the journal holds only redacted copies.

  const RUNTIME_LOCK_CHANNEL = "cf-runtime-lock";
  const RUNTIME_LOG_TAIL_LINES = 60;
  const RUNTIME_TEXT_CHARS = 3000;

  // Every line below is written inside the step that made the outcome it reports: the body replays from the top, and a
  // replay returns the journaled result without running the step, so the line is said once per real run of the step.
  function* sayRuntime(ctx: RunName, project: string, line: string): Flow<void> {
    yield* e.logInfo(`${ctx.id} runtime (run ${ctx.runId}, project ${project === "" ? "-" : project}): ${line}`);
  }

  const planLine = (plan: RuntimePlan): string =>
    `plan ${plan.outcome}${plan.detail === "" ? "" : `: ${plan.detail}`}${plan.conflicts.length > 0 ? `; isolation conflicts: ${plan.conflicts.join("; ")}` : ""}`;
  const startLine = (started: RuntimeStart): string => `start ${started.outcome}${started.detail === "" ? "" : `: ${started.detail}`}`;
  const stopLine = (stopped: { outcome: RuntimeStop["outcome"]; detail: string }): string =>
    stopped.outcome === "stopped" ? "stopped" : `stop ${stopped.outcome}: ${stopped.detail}`;

  function* releaseRuntimeLock(repo: string, runId: string): Flow<boolean> {
    const holder = yield* runtimeLockEntry(repo).get;
    if (holder !== runId) return false;
    yield* runtimeLockEntry(repo).update((cur) => P.runtimeLockReleased(cur, runId));
    yield* e.signalAll(RUNTIME_LOCK_CHANNEL);
    return true;
  }

  function* tryTakeRuntimeLock(ctx: Ctx, project: string): Flow<boolean> {
    const live = yield* liveCfRuns();
    const seen: { before: string | null } = { before: null };
    const next = yield* runtimeLockEntry(ctx.task.repo).update((cur) => {
      seen.before = cur;
      return P.runtimeLockDecision(cur, live, ctx.runId).holder;
    });
    const decision = P.runtimeLockDecision(seen.before, live, ctx.runId);
    yield* sayRuntime(ctx, project, `lock ${decision.kind}${seen.before ? ` (held by ${seen.before})` : ""}`);
    return next === ctx.runId;
  }

  // The setup cannot run beside another run of the repo: wait for the lock like for a slot (a signal or ten minutes).
  function* awaitRuntimeLock(ctx: Ctx, tag: string, project: string): Flow<void> {
    for (let i = 1; ; i++) {
      const isTaken = yield* e.step(`rt-lock-${tag}-${i}`, S.boolean, () => tryTakeRuntimeLock(ctx, project));
      if (isTaken) return;
      yield* e.wait(`rt-lock-${tag}-${i}/wait`, { channel: RUNTIME_LOCK_CHANNEL, timeout: "10 minutes" });
    }
  }

  // After the start slot: cf-owned projects of this instance that no live run can name are a crashed run's. A failed
  // cleanup is logged and the run goes on; a runtime that cannot be used stops the run at its plan.
  function* stopOrphans(ctx: RunName, rt: PolicyModule.RuntimeSettings): Flow<ReadonlyArray<string>> {
    const named = d.runtime.instance();
    if (named.kind !== "instance") {
      yield* sayRuntime(ctx, "", `orphan cleanup skipped: ${P.runtimeProblemText(named)}`);
      return [];
    }
    const listed = yield* e.promise(() => d.runtime.listOwned());
    if (listed.kind !== "listed") {
      yield* sayRuntime(ctx, "", `orphan cleanup skipped, cannot list the projects: ${P.runtimeProblemText(listed)}`);
      return [];
    }
    const live = yield* liveCfRuns();
    const stopped: string[] = [];
    for (const project of P.orphanProjects(named.instance, listed.projects, [...live])) {
      const result = yield* e.promise(() => d.runtime.stop(project, { timeoutMinutes: rt.stopTimeoutMinutes }));
      if (result.kind === "stopped") stopped.push(project);
      yield* sayRuntime(ctx, project, result.kind === "stopped" ? "orphan stopped" : `orphan stop failed: ${P.runtimeProblemText(result)}`);
    }
    return stopped;
  }

  const planStack = (runId: string, phase: PolicyModule.RuntimePhase, rt: PolicyModule.RuntimeSettings, dir: string) => async (): Promise<RuntimePlan> => {
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    const named = d.runtime.instance();
    if (named.kind !== "instance") return { outcome: "unavailable", project: "", detail: safe(P.runtimeProblemText(named)), conflicts: [] };
    const project = P.runtimeProjectName(named.instance, phase, runId);
    if (project === null) return { outcome: "refused", project: "", detail: `run id ${runId} gives no project name`, conflicts: [] };
    const setup = P.runtimeSetup(rt, dir);
    const described = await d.runtime.describe(setup);
    if (described.kind === "unavailable") return { outcome: "unavailable", project, detail: safe(P.runtimeProblemText(described)), conflicts: [] };
    if (described.kind === "refused") return { outcome: "refused", project, detail: safe(described.reason), conflicts: [] };
    if (described.kind === "failed") return { outcome: "failed", project, detail: safe(described.reason), conflicts: [] };
    const problems = P.runtimeModelProblems(rt, described.model);
    if (problems.length > 0) return { outcome: "invalid", project, detail: safe(problems.join("; ")), conflicts: [] };
    const conflicts = P.isolationConflicts(described.model, setup.projectDir).map((c) => `${c.service}: ${c.setting}`);
    return { outcome: "ready", project, detail: "", conflicts };
  };

  // The brief of the acceptance agent on the runtime path: today's acceptance brief plus the running product and its rules.
  const runtimeBrief = (ctx: Ctx, rt: PolicyModule.RuntimeSettings, commit: string, project: string, services: ReadonlyArray<PolicyModule.StartedService>, logTail: string): string =>
    P.fill(ctx.prompts["acceptance-runtime"] ?? "", {
      id: ctx.id, title: ctx.task.title, branch: ctx.branch, baseRef: ctx.cfg.baseRef, acceptance: P.bullets(ctx.spec.acceptance),
      verifyCommand: ctx.cfg.verifyCommand, verifiedSha: commit, commit, service: rt.service, project,
      services: P.runtimeServicesText(services), logTail,
    });

  // Refuses unless the worktree is at the commit, then starts the stack and joins its network. Never throws for a Docker
  // outcome: every end is a value, and a stack that failed to start is left for the stop step. `briefFor` writes the agent's brief
  // once the stack is up (the acceptance agent's before the merge, the live-check agent's after it).
  type BriefFor = (project: string, services: ReadonlyArray<PolicyModule.StartedService>, logTail: string) => string;
  const startStack = (
    ctx: Ctx, rt: PolicyModule.RuntimeSettings, phase: PolicyModule.RuntimePhase, dir: string, commit: string, project: string, briefFor: BriefFor,
  ) => async (): Promise<RuntimeStart> => {
    const setup = P.runtimeSetup(rt, dir);
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    const ended = (outcome: RuntimeStart["outcome"], detail: string, logTail = "", services: ReadonlyArray<PolicyModule.StartedService> = [], named = project): RuntimeStart => ({
      commit, project: named, setup, outcome, detail: safe(detail), logTail: P.tail(safe(logTail), RUNTIME_TEXT_CHARS), services, brief: "",
    });
    const head = await d.git.head(dir);
    if (head !== commit) return ended("refused", `the worktree HEAD is ${head ?? "unknown"}, not the commit ${commit}`);
    const started = await d.runtime.start({ runId: ctx.runId, phase, setup, timeoutMinutes: rt.startTimeoutMinutes });
    if (started.kind === "unavailable") return ended("unavailable", P.runtimeProblemText(started));
    if (started.kind === "refused") return ended("refused", started.reason);
    if (started.kind === "failed") return ended("failed", started.reason, started.logTail, [], started.project);
    if (started.kind === "timedOut") return ended("timedOut", `the start did not finish within ${rt.startTimeoutMinutes} minutes`, started.logTail, [], started.project);
    const joined = await d.runtime.connect(started.project);
    if (joined.kind !== "connected") {
      return ended("joinFailed", `cf could not join the network of ${started.project}: ${P.runtimeProblemText(joined)}`, "", [], started.project);
    }
    const logs = await d.runtime.logs(started.project, { tailLines: RUNTIME_LOG_TAIL_LINES });
    const logTail = logs.kind === "logs" ? logs.text : `(no logs: ${P.runtimeProblemText(logs)})`;
    const result = ended("started", "", logTail, started.services, started.project);
    return { ...result, brief: safe(briefFor(started.project, started.services, result.logTail)) };
  };

  // After the verdict, always: leave the network and remove the stack. "Already gone" is success (port.stop). A failure is
  // recorded here and logged, and changes nothing about the verdict. The lock is given back only once the stack is gone.
  function* stopProject(ctx: Ctx, rt: PolicyModule.RuntimeSettings, plan: RuntimePlan): Flow<{ outcome: RuntimeStop["outcome"]; detail: string }> {
    const result = yield* e.promise(() => d.runtime.stop(plan.project, { timeoutMinutes: rt.stopTimeoutMinutes }));
    if (result.kind === "stopped" && plan.conflicts.length > 0) yield* releaseRuntimeLock(ctx.task.repo, ctx.runId);
    return { outcome: result.kind, detail: result.kind === "stopped" ? "" : d.runtime.redact(P.runtimeProblemText(result), rt.envFile) };
  }

  function* stopStack(ctx: Ctx, rt: PolicyModule.RuntimeSettings, plan: RuntimePlan, verdict: Acceptance | null): Flow<RuntimeStop> {
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    const stopped = yield* stopProject(ctx, rt, plan);
    yield* sayRuntime(ctx, plan.project, stopLine(stopped));
    const accept: Acceptance | null = verdict === null ? null : {
      passed: verdict.passed,
      results: verdict.results.map((x) => ({ criterion: safe(x.criterion), met: x.met, evidence: safe(x.evidence) })),
    };
    return { project: plan.project, ...stopped, accept };
  }

  function* stopRound(ctx: Ctx, rt: PolicyModule.RuntimeSettings, tag: string, plan: RuntimePlan, verdict: Acceptance | null): Flow<RuntimeStop> {
    return yield* guarded(ctx.who, `rt-stop-${tag}`, S.runtimeStop, () => stopStack(ctx, rt, plan, verdict));
  }

  // One acceptance round on the runtime path: plan → lock → start → agent → stop. A product that does not start is a failed
  // round for the implementer; a runtime that cannot be used stops the run. Each attempt of the agent (a usage limit or
  // a retry after a failure) gets its own stack, because the stack is stopped before anybody is asked.
  function* runtimeAcceptance(ctx: Ctx, rt: PolicyModule.RuntimeSettings, at: Handoff, c: number, r: number, commit: string): Flow<{
    accept: Acceptance; check: PolicyModule.RuntimeCheck;
  }> {
    const { cfg, who, branch } = ctx;
    const name = `accept-${c}-${r}`;
    let current: AgentOptions<Acceptance> | null = null;
    const startFailed = (outcome: "failed" | "timedOut", detail: string, logTail: string): Acceptance =>
      ({ passed: false, results: [P.startFailureResult(commit, outcome, rt.readiness, detail, logTail)] });
    for (let a = 1; ; a++) {
      const n = a === 1 ? name : `${name}#${a}`;
      const tag = `${c}-${r}${a === 1 ? "" : `#${a}`}`;
      yield* gateAgent(who, n);

      const plan = yield* guarded(ctx.who, `rt-plan-${tag}`, S.runtimePlan, ioSaying(
        planStack(ctx.runId, "pre", rt, at.worktreePath), (made) => sayRuntime(ctx, made.project, planLine(made))));
      const planVerdict = P.runtimeVerdict(plan.outcome);
      if (planVerdict === "stop") return yield* e.stop(`runtime check ${plan.outcome}: ${plan.detail}`);
      if (planVerdict === "send-back") {
        return { accept: startFailed("failed", plan.detail, ""), check: { commit, project: plan.project, services: [], verdict: "failed" } };
      }
      if (plan.conflicts.length > 0) yield* awaitRuntimeLock(ctx, tag, plan.project);

      const started = yield* guarded(ctx.who, `rt-start-${tag}`, S.runtimeStart, ioSaying(
        startStack(ctx, rt, "pre", at.worktreePath, commit, plan.project, (project, services, logTail) => runtimeBrief(ctx, rt, commit, project, services, logTail)),
        (began) => sayRuntime(ctx, began.project, startLine(began))));
      const startVerdict = P.runtimeVerdict(started.outcome);
      const services = started.services.map((x) => x.name);

      if (startVerdict !== "go") {
        yield* stopRound(ctx, rt, tag, plan, null);
        if (startVerdict === "stop") return yield* e.stop(`runtime check ${started.outcome}: ${started.detail}`);
        return {
          accept: startFailed(started.outcome === "timedOut" ? "timedOut" : "failed", started.detail, started.logTail),
          check: { commit, project: started.project, services, verdict: "failed" },
        };
      }

      const options: AgentOptions<Acceptance> = current === null
        ? {
          project: cfg.project, title: `${ctx.id} acceptance ${c}.${r} ${ctx.task.title}`, model: cfg.reviewer,
          runtimeMode: "full-access", timeout: "1 hour", returns: S.acceptance,
          workspace: { type: "worktree", baseRef: branch, branch: `${branch}--accept-${c}-${r}` }, brief: started.brief,
        }
        : { ...current, brief: started.brief };
      const res: AgentTry<Acceptance> = yield* e.agentTry(n, options);
      const stopped = yield* stopRound(ctx, rt, tag, plan, res.outcome === "done" ? res.value : null);
      if (res.outcome === "done") {
        // the stop step wrote down the verdict redacted, and it always has one when the agent delivered
        const accept = stopped.accept as Acceptance;
        return { accept, check: { commit, project: started.project, services, verdict: accept.passed ? "passed" : "failed" } };
      }
      if (res.thread) current = { thread: res.thread, brief: started.brief, returns: S.acceptance, timeout: "1 hour" };
      yield* settleFailure(who, name, n, res.reason);
    }
  }

  // ---------- post-merge live check (L61 task 4) ----------
  // One flow for every merge path (the YOLO merge, a person's `merge`, a merge seen on GitHub): the product runs on the commit
  // that is really on the base now. Every step name starts with `pm-`; the lock steps are `rt-lock-pm-<i>`. Docker, git and GitHub
  // are touched only inside steps, so a replay names the stack and the worktree it has and never opens a second revert PR.
  // The end is a pure verdict (policy.postMergeVerdict): pass, broken (revert PR + hold) or cannot-judge (hold, no revert PR).

  const liveCheckBrief = (ctx: Ctx, rt: PolicyModule.RuntimeSettings, prUrl: string, base: PostBase, project: string,
    services: ReadonlyArray<PolicyModule.StartedService>, logTail: string): string =>
    P.fill(ctx.prompts["live-check"] ?? "", {
      id: ctx.id, title: ctx.task.title, pr: prUrl, sha: base.tip, mergeCommit: base.mergeCommit, baseRef: ctx.cfg.baseRef, dir: base.dir,
      acceptance: P.bullets(ctx.spec.acceptance), baseline: P.bullets(P.baselineChecks(rt)), service: rt.service, project,
      services: P.runtimeServicesText(services), logTail,
    });

  type PostSay = (line: string) => Eff<void>;

  // After the agent, always: stop the stack of the merged base, and write down the agent's report and failure redacted.
  function* stopPostStack(
    ctx: Ctx, rt: PolicyModule.RuntimeSettings, plan: RuntimePlan, res: AgentTry<PolicyModule.LiveReport> | null, say: PostSay,
  ): Flow<PostStop> {
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    if (res !== null) yield* say(`agent ${res.outcome}`);
    const stopped = yield* stopProject(ctx, rt, plan);
    yield* say(stopLine(stopped));
    const report = res !== null && res.outcome === "done" ? res.value : null;
    return {
      project: plan.project, ...stopped,
      report: report === null ? null : {
        isLive: { met: report.isLive.met, evidence: safe(report.isLive.evidence) },
        criteria: report.criteria.map((x) => ({ criterion: safe(x.criterion), isUserVisible: x.isUserVisible, met: x.met, evidence: safe(x.evidence) })),
        baseline: report.baseline.map((x) => ({ check: safe(x.check), met: x.met, evidence: safe(x.evidence) })),
      },
      failure: res !== null && res.outcome === "failed" ? safe(res.reason) : "",
    };
  }

  // The stages after the merged base is in place; it ends at the first stage that cannot go on, or at the agent's report.
  function* checkMergedBase(
    ctx: Ctx, rt: PolicyModule.RuntimeSettings, prRef: PullRequestRef, postMerge: { command: string | null; timeoutMinutes: number },
    base: PostBase, say: PostSay, at: { project: string },
  ): Flow<PolicyModule.PostMergeEnd> {
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    const command = postMerge.command;
    if (command !== null) {
      const ran = yield* guarded(ctx.who, "pm-command", S.live, ioSaying(async () => {
        const run = await d.git.commandIn({ dir: base.dir, command, timeoutMinutes: postMerge.timeoutMinutes });
        return { ...run, tail: safe(run.tail) };
      }, (result) => say(`command ${result.ok ? "passed" : "failed"}`)));
      if (!ran.ok) return { stage: "command", command, tail: ran.tail };
    }
    const plan = yield* guarded(ctx.who, "pm-plan", S.runtimePlan, ioSaying(planStack(ctx.runId, "post", rt, base.dir), (made) => {
      at.project = made.project === "" ? "-" : made.project;
      return say(planLine(made));
    }));
    at.project = plan.project === "" ? "-" : plan.project;
    if (plan.outcome !== "ready") return { stage: "plan", outcome: plan.outcome, detail: plan.detail };
    if (plan.conflicts.length > 0) yield* awaitRuntimeLock(ctx, "pm", plan.project);

    const started = yield* guarded(ctx.who, "pm-start", S.runtimeStart, ioSaying(
      startStack(ctx, rt, "post", base.dir, base.tip, plan.project, (project, services, logTail) => liveCheckBrief(ctx, rt, prRef.url, base, project, services, logTail)),
      (began) => {
        at.project = began.project;
        return say(startLine(began));
      }));
    at.project = started.project;

    let res: AgentTry<PolicyModule.LiveReport> | null = null;
    if (started.outcome === "started") {
      yield* awaitPauseEnd("live-check");
      res = yield* e.agentTry("live-check", {
        project: ctx.cfg.project, title: `${ctx.id} live check ${ctx.task.title}`, model: ctx.cfg.reviewer,
        runtimeMode: "full-access", timeout: "1 hour", returns: S.liveReport,
        workspace: { type: "worktree", baseRef: base.tip, branch: `${ctx.branch}--live-check` }, brief: started.brief,
      });
    }
    const stopped = yield* guarded(ctx.who, "pm-stop", S.postStop, () => stopPostStack(ctx, rt, plan, res, say));

    if (started.outcome !== "started") return { stage: "start", outcome: started.outcome, detail: started.detail };
    if (stopped.report === null) return { stage: "agent", reason: stopped.failure };
    return { stage: "report", report: stopped.report, criteria: ctx.spec.acceptance.length, baseline: P.baselineChecks(rt).length };
  }

  function* setHold(ctx: Ctx, step: string, reason: string, prUrl: string, revertPr: string | null): Flow<void> {
    yield* e.step(step, S.void, function* () {
      yield* holdEntry(ctx.task.repo).set({ since: new Date(d.clock.now()).toISOString(), reason, pr: prUrl, revertPr, runId: ctx.runId });
    });
  }

  // L54: the revert PR by GitHub's own act, else `git revert` of the merge commit; then the repo hold. The workflow never
  // merges the revert PR. `step` prefixes the step names. Returns what the stop message says of it.
  function* revertAndHold(ctx: Ctx, pr: PullRequestRef, step: string, reason: string): Flow<string> {
    const viaAct = yield* d.github.revert(pr, `${step}-revert`);
    const isRequested = viaAct.kind === "requested";
    let revertPr: string | null;
    if (isRequested) {
      revertPr = yield* guarded(ctx.who, `${step}-revert-find`, S.stringOrNull, io(async () => {
        const found = await d.github.findRevertPr(pr, `${ctx.id}: ${ctx.task.title}`);
        return found.kind === "found" ? found.url : null;
      }));
    } else {
      const viaGit = yield* e.stepTry(`${step}-revert-git`, S.string, io(() => d.git.revertByGit({
        project: ctx.cfg.project, baseRef: ctx.cfg.baseRef, runId: ctx.runId, prUrl: pr.url, id: ctx.id, title: ctx.task.title,
      })));
      revertPr = viaGit.outcome === "done" ? viaGit.value : null;
    }
    yield* setHold(ctx, `${step}-hold`, reason, pr.url, revertPr);
    return P.revertNoteText(revertPr, isRequested);
  }

  // Runs after the run knows the PR is merged. `merged` is the result the path would have returned without a check.
  function* postMergeCheck(
    ctx: Ctx, rt: PolicyModule.RuntimeSettings, prRef: PullRequestRef, postMerge: { command: string | null; timeoutMinutes: number }, merged: RunResult,
  ): Flow<RunResult> {
    const safe = (text: string): string => d.runtime.redact(text, rt.envFile);
    const at = { sha: "-", project: "-" };
    const say: PostSay = (line) => e.logInfo(`${ctx.id} post-merge (run ${ctx.runId}, PR ${prRef.url}, sha ${at.sha}, project ${at.project}): ${line}`);

    const retries: string[] = [];
    const tryBase = async (): Promise<PostBase> => {
      const read = await d.github.readPr(prRef);
      return read.kind !== "read"
        ? { outcome: "not-on-base", tip: "", mergeCommit: "", dir: "", detail: `could not read the PR: ${P.prFailureText(read)}` }
        : await d.git.prepareBase({ project: ctx.cfg.project, baseRef: ctx.cfg.baseRef, runId: ctx.runId, mergeCommit: read.pr.mergeCommit });
    };
    const base = yield* guarded(ctx.who, "pm-base", S.postBase, function* (): Flow<PostBase> {
      const found = yield* e.promise(async (): Promise<PostBase> => {
        let tried = await tryBase();
        for (let attempt = 1; attempt < POST_BASE_TRIES && P.isPostBaseRetryable(tried.outcome); attempt++) {
          retries.push(`base try ${attempt} of ${POST_BASE_TRIES} was ${tried.outcome}: ${safe(tried.detail)}; trying again in ${POST_BASE_PAUSE_SECONDS}s`);
          await d.pause(POST_BASE_PAUSE_SECONDS);
          tried = await tryBase();
        }
        return { ...tried, detail: safe(tried.detail) };
      });
      for (const line of retries) yield* say(line);
      at.sha = found.tip === "" ? "-" : found.tip;
      yield* say(`base ${found.outcome}${found.detail === "" ? "" : `: ${found.detail}`}; merge commit ${found.mergeCommit === "" ? "-" : found.mergeCommit}`);
      return found;
    });
    at.sha = base.tip === "" ? "-" : base.tip;

    const notReady = base.outcome;
    const end: PolicyModule.PostMergeEnd = notReady !== "ready"
      ? { stage: "base", outcome: notReady, detail: base.detail }
      : yield* checkMergedBase(ctx, rt, prRef, postMerge, base, say, at);

    const verdict = P.postMergeVerdict(end);
    yield* guarded(ctx.who, "pm-drop", S.string, ioSaying(() => d.git.dropBase({ project: ctx.cfg.project, runId: ctx.runId }), function* (dropped) {
      yield* say(dropped === "" ? "worktree removed" : `worktree not removed: ${dropped}`);
      yield* say(`verdict ${verdict.kind}${verdict.kind === "pass" ? "" : `: ${verdict.reason}`}`);
    }));
    if (verdict.kind === "pass") return { ...merged, outcome: "merged, live check passed" };

    const reason = P.postMergeHoldReason(verdict, prRef.url);
    if (verdict.kind === "cannot-judge") {
      yield* setHold(ctx, "pm-hold", reason, prRef.url, null);
      return yield* e.stop(P.postMergeStopMessage(verdict, prRef.url, ctx.task.repo, null));
    }
    const note = yield* revertAndHold(ctx, prRef, "pm", reason);
    return yield* e.stop(P.postMergeStopMessage(verdict, prRef.url, ctx.task.repo, note));
  }

  // One cycle: rebase → verify (+e2e) → red check ⟲ fix → review ⟲ fix → acceptance ⟲ fix. `c` keeps names unique.
  function* cycle(ctx: Ctx, thread: Thread, start: Handoff, c: number): Flow<{
    handoff: Handoff; review: Review; accept: Acceptance | null; rounds: number; runtime: PolicyModule.RuntimeCheck | null;
    verify: Check | null;
  }> {
    const { cfg, who, branch, prompts } = ctx;
    let h = start;
    let review: Review | undefined;
    let accept: Acceptance | null = null;
    let runtime: PolicyModule.RuntimeCheck | null = null;
    let rounds = 0;
    let verifiedSha: string | undefined;
    let verified: Check | null = null;
    const fix = function* (name: string, brief: string): Flow<Handoff> {
      return (yield* runAgent(who, name, { thread, returns: S.handoff, timeout: "1 hour", brief })).value;
    };

    for (let r = 1; r <= cfg.maxReviewRounds; r++) {
      rounds = r;
      for (let i = 1; ; i++) {
        const k = `${c}-${r}-${i}`;
        const at = h;
        const rb = yield* guarded(who, `rebase-${k}`, S.rebase, io(() => d.git.rebase(at.worktreePath, cfg.baseRef)));
        let failed: Check | null = null;
        if (rb.ok) {
          const v = yield* guarded(who, `verify-${k}`, S.check, io(() => d.git.verify(at.worktreePath, cfg.baseRef, cfg.verifyCommand)));
          failed = v.ok ? null : v;
          if (v.ok && cfg.e2eCommand) {
            const x = yield* guarded(who, `e2e-${k}`, S.check, io(() => d.git.e2e(at.worktreePath, cfg.e2eCommand)));
            failed = x.ok ? null : x;
          }
          if (!failed) failed = yield* redCheck(ctx, at, k, v.head);
          if (!failed) { verifiedSha = v.head; verified = v; break; }
        }
        if (i > cfg.maxVerifyFixes) {
          return yield* e.stop(`still failing after ${cfg.maxVerifyFixes} fixes: ${rb.ok ? failed?.reason : `rebase conflicts ${rb.detail}`}`);
        }
        h = rb.ok
          ? yield* fix(`fix-check-${k}`, [
            `The pipeline's gate failed (${failed?.reason}) at ${failed?.head}. Output tail:`,
            "```", failed?.tail ?? "", "```", "Fix it, commit, re-run verify, and submit the output again."].join("\n"))
          : yield* fix(`fix-rebase-${k}`, [
            `Rebasing onto origin/${cfg.baseRef} (${rb.onto}) conflicts in:`, "```", rb.detail, "```",
            `Run \`git fetch origin && git rebase origin/${cfg.baseRef}\`, resolve keeping both sides' intent,`,
            "finish the rebase, re-run verify, and submit the output again."].join("\n"));
      }

      review = (yield* runAgent(who, `review-${c}-${r}`, {
        project: cfg.project, title: `${ctx.id} review ${c}.${r} ${ctx.task.title}`, model: cfg.reviewer,
        runtimeMode: "full-access", timeout: "1 hour", returns: S.review,
        workspace: { type: "worktree", baseRef: branch, branch: `${branch}--review-${c}-${r}` },
        brief: P.fill(prompts.review, {
          id: ctx.id, title: ctx.task.title, brief: ctx.task.brief, spec: specText(ctx.spec), branch,
          baseRef: cfg.baseRef, verifyCommand: cfg.verifyCommand, summary: h.summary,
        }),
      })).value;
      if (review.verdict !== "approve") {
        if (r === cfg.maxReviewRounds) return yield* e.stop(`review still requests changes after ${r} rounds: ${review.issues.join("; ")}`);
        h = yield* fix(`fix-review-${c}-${r}`, ["An independent reviewer requested changes:", P.bullets(review.issues),
          "Address them (or explain in the summary why one is wrong), commit, re-run verify, submit again."].join("\n"));
        continue;
      }
      if (!cfg.acceptance) break;
      if (ctx.runtime === null) {
        accept = (yield* runAgent(who, `accept-${c}-${r}`, {
          project: cfg.project, title: `${ctx.id} acceptance ${c}.${r} ${ctx.task.title}`, model: cfg.reviewer,
          runtimeMode: "full-access", timeout: "1 hour", returns: S.acceptance,
          workspace: { type: "worktree", baseRef: branch, branch: `${branch}--accept-${c}-${r}` },
          brief: P.fill(prompts.acceptance, {
            id: ctx.id, title: ctx.task.title, branch, baseRef: cfg.baseRef, acceptance: P.bullets(ctx.spec.acceptance),
            verifyCommand: cfg.verifyCommand, verifiedSha: verifiedSha ?? "",
          }),
        })).value;
      } else {
        const judged = yield* runtimeAcceptance(ctx, ctx.runtime, h, c, r, verifiedSha ?? h.commit);
        accept = judged.accept;
        runtime = judged.check;
      }
      if (accept.passed) break;
      if (r === cfg.maxReviewRounds) return yield* e.stop(`acceptance still failing after ${r} rounds`);
      h = yield* fix(`fix-accept-${c}-${r}`, ["Acceptance checks failed:",
        P.bullets(accept.results.filter((x) => !x.met).map((x) => `${x.criterion} — ${x.evidence}`)),
        "Fix them, commit, re-run verify, and submit the output again."].join("\n"));
    }
    return { handoff: h, review: review as Review, accept, rounds, runtime, verify: verified };
  }

  // ---------- walkthrough page (cf@10, L83) ----------
  // Orientation for the person about to review: the page never blocks or fails the run. Whatever goes wrong ends in one log
  // line (`walkthrough-skip-<k>`) and the ask goes out without the link. The agent does not go through `runAgent`: its failure
  // would ask a person, and the budget and pause gates would stop or hold the run for a page. Returns the page's URL, or null.
  function* walkthrough(ctx: Ctx, at: Handoff, pr: PullRequestRef, k: number, summary: string, verify: Check | null): Flow<string | null> {
    const { cfg, id } = ctx;
    const skipped = function* (reason: string): Flow<null> {
      yield* e.step(`walkthrough-skip-${k}`, S.void, function* () {
        yield* e.logInfo(P.walkthroughSkipLine(id, P.prNumberOf(pr.url), reason));
      });
      return null;
    };
    const checked = yield* e.stepTry(`walkthrough-check-${k}`, S.walkthroughPlan, function* (): Flow<WalkthroughPlan> {
      const prNumber = P.prNumberOf(pr.url);
      const isIgnored = prNumber === null ? null : yield* e.promise(() => d.walkthrough.isIgnored({ project: cfg.project, prNumber }));
      const decision = P.walkthroughDecision({ prNumber, isIgnored });
      if (decision.kind === "skip") return { build: false, prNumber: prNumber ?? 0, reason: decision.reason };
      yield* e.promise(() => d.walkthrough.reset({ project: cfg.project, prNumber: decision.prNumber }));
      const head = yield* e.promise(() => d.git.head(at.worktreePath));
      return { build: true, prNumber: decision.prNumber, reason: P.walkthroughHeadNote(head) };
    });
    if (checked.outcome === "failed") return yield* skipped(`the check failed: ${checked.reason}`);
    const plan = checked.value;
    if (!plan.build) return yield* skipped(plan.reason);

    const name = `walkthrough-${k}`;
    const brief = P.fill(ctx.prompts.walkthrough ?? "", {
      id, title: ctx.task.title, prNumber: String(plan.prNumber), prUrl: pr.url, branch: ctx.branch, baseRef: cfg.baseRef,
      skill: d.walkthrough.skillPath, dataPath: d.walkthrough.dataPath(cfg.project, plan.prNumber), summary,
      verifyCommand: cfg.verifyCommand, ...P.verifyProofVars(P.walkthroughHeadOf(plan.reason), verify),
    });
    let current: AgentOptions<string> = {
      project: cfg.project, title: `${id} walkthrough ${k} ${ctx.task.title}`, model: P.walkthroughModel(cfg),
      runtimeMode: "full-access", timeout: "30 minutes", returns: S.string,
      workspace: { type: "worktree", baseRef: ctx.branch, branch: `${ctx.branch}--walkthrough-${k}` }, brief,
    };
    const retry = (thread: Thread, problems: string): AgentOptions<string> => ({
      thread, returns: S.string, timeout: "30 minutes",
      brief: ["The pipeline could not use your page data:", "```", problems, "```", "Fix the JSON file, and submit its path again."].join("\n"),
    });
    let reason = "";
    for (let a = 1; a <= P.WALKTHROUGH_MAX_ATTEMPTS; a++) {
      const res = yield* e.agentTry(a === 1 ? name : `${name}#${a}`, current);
      if (res.outcome === "failed") {
        reason = `the agent failed: ${res.reason}`;
        if (res.thread) current = retry(res.thread, reason);
        continue;
      }
      const rendered = yield* e.stepTry(`walkthrough-render-${k}-${a}`, S.walkthroughRender, io(async (): Promise<WalkthroughRender> => {
        const made = await d.walkthrough.render({ worktree: at.worktreePath, project: cfg.project, prNumber: plan.prNumber });
        return made.ok ? { ok: true, reason: "" } : { ok: false, reason: P.tail(made.reason, WALKTHROUGH_REASON_CHARS) };
      }));
      if (rendered.outcome === "done" && rendered.value.ok) return d.walkthrough.pageUrl(cfg.project, plan.prNumber);
      reason = rendered.outcome === "done" ? `render.py rejected the page data: ${rendered.value.reason}` : `the render step failed: ${rendered.reason}`;
      current = retry(res.thread, reason);
    }
    return yield* skipped(`${P.WALKTHROUGH_MAX_ATTEMPTS} attempts failed, last: ${reason}`);
  }

  // ---------- the body ----------

  function* body(task: Task, runCtx: { readonly id: string }): Flow<RunResult> {
    const cfg = task.config;
    const runId = runCtx.id;
    const { isYolo, postMerge } = P.yoloSettings(cfg);
    const id = task.id ?? (yield* e.step("id", S.string, allocateId));
    const label = `${id} ${task.title}`;
    const budget = B.budgetSettings(cfg);
    const who: Who = { label, id, budget: B.isBudgetOn(budget) ? budget : null, task, runId, slot: { isHeld: false } };
    yield* e.title(label);
    yield* e.tags(["cf", task.repo, id, ...(task.source ? ["debt"] : [])]);
    if (P.isSameModel(cfg.implementer, cfg.reviewer)) return yield* e.stop("reviewer must use a different model than the implementer");
    const runtimeConfig = P.runtimeConfig(cfg);
    if (runtimeConfig.kind === "invalid") {
      const reason = P.runtimeProblemsReason(runtimeConfig.problems);
      yield* e.logInfo(`${id} runtime (run ${runId}): ${reason}`);
      return yield* e.stop(reason);
    }
    const runtime = runtimeConfig.kind === "on" ? runtimeConfig.settings : null;
    const branch = P.branchFor(id, task.title);
    const prompts = yield* guarded(who, "prompts", S.prompts, io(() => d.prompts.load())); // pinned per run
    const rules = prompts.rules;

    yield* awaitHold(task.repo);
    yield* acquire(who, "start", true);
    if (runtime !== null) yield* guarded(who, "rt-orphans", S.runIds, () => stopOrphans({ id, runId }, runtime));

    // discuss → spec gate
    const disc = yield* runAgent(who, "discuss", {
      project: cfg.project, title: `${id} ${task.title}`, model: cfg.implementer, runtimeMode: "full-access",
      workspace: { type: "worktree", baseRef: `origin/${cfg.baseRef}`, branch, startFromOrigin: true },
      timeout: "1 hour", returns: S.spec,
      brief: P.fill(prompts.discuss, { id, title: task.title, brief: task.brief, maxAmbiguity: String(cfg.autoGateMaxAmbiguity), rules }),
    });
    const thread = disc.thread;
    const specGate = yield* gate(who, "spec", P.effectiveGateMode(cfg.specGate, isYolo), cfg.autoGateMaxAmbiguity, disc.value, thread, S.spec,
      (s: Spec) => [specText(s), "Questions:", P.bullets(s.questions), `Ambiguity: ${s.ambiguity}`].join("\n"));
    const spec = specGate.value;
    const answers = specGate.answers.length ? `\nHuman answers so far:\n${P.bullets(specGate.answers)}\n` : "";

    // plan → plan gate
    let planAnswers: ReadonlyArray<string> = [];
    if (cfg.planGate !== "none") {
      const plan = yield* runAgent(who, "plan", { thread, returns: S.plan, timeout: "1 hour", brief: P.fill(prompts.plan, { answers, rules }) });
      const pg = yield* gate(who, "plan", P.effectiveGateMode(cfg.planGate, isYolo), cfg.autoGateMaxAmbiguity, plan.value, thread, S.plan,
        (p: Plan) => ["Steps:", P.bullets(p.steps), "Files:", P.bullets(p.files), "Risks:", P.bullets(p.risks)].join("\n"));
      planAnswers = pg.answers;
    }
    const allAnswers = [...specGate.answers, ...planAnswers];

    const impl = yield* runAgent(who, "implement", {
      thread, returns: S.handoff, timeout: "2 hours",
      brief: P.fill(prompts.implement, {
        id, title: task.title, verifyCommand: cfg.verifyCommand, rules,
        answers: allAnswers.length ? `\nHuman answers:\n${P.bullets(allAnswers)}\n` : "",
      }),
    });
    const ctx: Ctx = { task, cfg, id, runId, who, branch, spec, prompts, runtime };
    let done = yield* cycle(ctx, thread, impl.value, 1);

    const pr = yield* guarded(who, "publish-pr", S.pr, function* () {
      const h = done.handoff;
      yield* e.promise(() => d.git.push(h.worktreePath, branch));
      const existing = yield* e.promise(() => d.github.findPrForBranch(h.worktreePath, branch));
      if (existing.kind === "found") return { url: existing.url, created: false };
      if (existing.kind === "failed") throw new Error(`looking for the PR of ${branch} failed: ${existing.reason}`);
      const text = P.prBody({
        id, version: d.version, goal: spec.goal, summary: h.summary, verifyCommand: cfg.verifyCommand, commit: h.commit,
        e2eCommand: cfg.e2eCommand, reviewerModel: cfg.reviewer.model, reviewVerdict: done.review.verdict, rounds: done.rounds,
        accept: done.accept, runtime: done.runtime,
      });
      const created = yield* e.promise(() => d.github.createPr({
        cwd: h.worktreePath, base: cfg.baseRef, head: branch, title: `${id}: ${task.title}`,
        body: runtime === null ? text : d.runtime.redact(text, runtime.envFile), isDraft: true,
      }));
      if (created.kind !== "created") throw new Error(`creating the PR failed: ${created.reason}`);
      return { url: created.url, created: true };
    });
    const prRef: PullRequestRef = { project: cfg.project, url: pr.url };
    let since = yield* e.step("pushed-at-0", S.string, io(async () => new Date(d.clock.now()).toISOString()));
    const pushBranch = (): (() => Flow<Pushed>) => io(() => d.git.push(done.handoff.worktreePath, branch));

    // YOLO (L54), instead of the human gate. Returns the run's result when it ended here (merged, merged
    // elsewhere), null to fall back to the human gate (checks still pending, or timed out, or GitHub refused the
    // merge for a reason other than a conflict: `mergeRefusal` holds its message). A merge that conflicts with
    // the base is a fix round, counted with the failing-checks rounds. Stops the run on closed PR, no more fix
    // rounds, or a failed live test (revert PR + hold).
    // A merge somebody else did: with the runtime on the product is checked on the base just the same.
    function* mergedOnGitHub(result: RunResult): Flow<RunResult> {
      return ctx.runtime === null ? result : yield* postMergeCheck(ctx, ctx.runtime, prRef, postMerge, result);
    }
    let mergeRefusal: string | null = null;
    function* yoloMerge(): Flow<RunResult | null> {
      yield* guarded(who, "yolo-ready", S.void, () => readyIfDraft(prRef));
      yield* e.sleep("yolo-settle-0", "2 minutes"); // let CI register its checks: "none" must not mean "not started"
      let fixes = 0;
      for (let k = 1; ; k++) {
        const at = yield* d.github.waitForChecks(`yolo-checks-${k}`, prRef, "30 minutes");
        const verdict = P.checksVerdict(at);
        if (verdict.kind === "merged") return yield* mergedOnGitHub({ pr: pr.url, outcome: "merged on GitHub", changes: 0 });
        if (verdict.kind === "closed") return yield* e.stop(verdict.reason);
        if (verdict.kind === "ask") return null;
        if (verdict.kind === "merge") {
          // A refused merge is data: one step `yolo-merge-<k>` journals the verdict.
          const merged = yield* d.github.mergeInOneStep(prRef, cfg.mergeMethod, `yolo-merge-${k}`);
          if (merged.kind === "merged") break;
          if (merged.kind === "failed") {
            mergeRefusal = merged.reason;
            return null;
          }
          fixes++;
          if (fixes > cfg.maxReviewRounds) return yield* e.stop(`merge still conflicts after ${cfg.maxReviewRounds} fix rounds: ${P.cut(merged.reason, 300)}`);
          // 20000 + k is clear of the failing-checks rounds (10000 + k) and the human gate (k + 1)
          done = yield* cycle(ctx, thread, done.handoff, 20000 + k);
          since = (yield* guarded(who, `yolo-merge-push-${k}`, S.pushed, pushBranch())).at;
          yield* e.sleep(`yolo-merge-settle-${k}`, "2 minutes");
          continue;
        }
        fixes++;
        if (fixes > cfg.maxReviewRounds) return yield* e.stop(`checks still failing after ${cfg.maxReviewRounds} fix rounds`);
        const failing = yield* guarded(who, `yolo-checks-read-${k}`, S.string, io(async () => {
          const read = await d.github.readChecks(prRef);
          return read.kind === "read" ? P.failingChecksText(read.checks) : `(could not read the checks: ${P.prFailureText(read)})`;
        }));
        const fixed = yield* runAgent(who, `fix-checks-${k}`, {
          thread, returns: S.handoff, timeout: "2 hours",
          brief: ["The PR's CI checks failed (name, state, link):", "```", failing, "```",
            "Find the cause (open the links with `gh` if you can), fix it, commit, re-run verify, and submit the output again."].join("\n"),
        });
        // 10000 + k stays clear of the human gate's k + 1 (at most ~400 polls), so cycle step names never repeat
        done = yield* cycle(ctx, thread, fixed.value, 10000 + k);
        since = (yield* guarded(who, `yolo-push-${k}`, S.pushed, pushBranch())).at;
        yield* e.sleep(`yolo-settle-${k}`, "2 minutes");
      }
      const result: RunResult = { pr: pr.url, outcome: "merged", changes: 0, commit: done.handoff.commit };
      if (ctx.runtime !== null) return yield* postMergeCheck(ctx, ctx.runtime, prRef, postMerge, result);
      const liveCommand = postMerge.command;
      if (liveCommand === null) return result;

      const live = yield* guarded(who, "yolo-live", S.live, io(() => d.git.live({
        project: cfg.project, baseRef: cfg.baseRef, runId, command: liveCommand, timeoutMinutes: postMerge.timeoutMinutes,
      })));
      if (live.ok) return { ...result, outcome: "merged, live test passed" };

      const reason = `live test failed after merging ${pr.url} (${liveCommand}): ${P.cut(live.tail.trim().split("\n").slice(-3).join(" | "), 240)}`;
      const revertNote = yield* revertAndHold(ctx, prRef, "yolo", reason);
      return yield* e.stop(`live test failed: ${pr.url} merged, ${revertNote}, ${task.repo} on hold (cf unhold ${task.repo})`);
    }

    if (isYolo) {
      const merged = yield* yoloMerge();
      if (merged !== null) return merged;
    }

    // The PR waits on a person, not on compute: give the run slot back, count it as in review.
    yield* e.step("slot-release-0", S.void, function* () {
      yield* releaseSlot(task.repo, runId);
      yield* markReviewing(task.repo, runId);
    });
    who.slot.isHeld = false;

    // Human gate: an ask, polled every 2 hours against GitHub (merged / closed / changes requested).
    // cf@10 (L83): a page for the head the person is about to look at, built once per head (k also counts the polls).
    let pageFor: string | null = null;
    let pageUrl: string | null = null;
    let changes = 0;
    for (let k = 1; k <= 400; k++) {
      if (P.hasWalkthrough(d.version) && done.handoff.commit !== pageFor) {
        pageFor = done.handoff.commit;
        pageUrl = yield* walkthrough(ctx, done.handoff, prRef, k, done.handoff.summary, done.verify);
      }
      const answer: Answer | null = yield* e.ask(`human-${k}`, {
        title: `${label}: review the ${isYolo ? "PR" : "draft PR"}`, kind: "review",
        choices: [
          { value: "merge", description: "Mark ready and merge" },
          { value: "changes", description: "Send feedback back to the implementer", requireReason: true },
          { value: "close", description: "Close the PR and drop the task" },
        ],
        links: [{ label: "Pull request", url: pr.url }, ...(pageUrl === null ? [] : [{ label: "Walkthrough", url: pageUrl }])],
        data: { summary: done.handoff.summary, commit: done.handoff.commit, review: done.review, acceptance: done.accept,
          ...(mergeRefusal !== null ? { mergeRefused: mergeRefusal } : {}) },
        timeout: "2 hours",
      });
      let feedback: string;
      if (answer === null) {
        const p = yield* guarded(who, `pr-poll-${k}`, S.prPoll, function* (): Flow<PrPoll> {
          const read = yield* e.promise(() => d.github.readPr(prRef, { since }));
          if (read.kind === "read") return { state: read.pr.state, changesRequested: P.changesRequestedSince(read.pr.reviews, since) };
          yield* e.logInfo(`${label} pr-poll-${k}: could not read ${pr.url}, state unknown until the next poll: ${P.prFailureText(read)}`);
          return { state: "unknown", changesRequested: null };
        });
        if (p.state === "merged") return yield* mergedOnGitHub({ pr: pr.url, outcome: "merged on GitHub", changes });
        if (p.state === "closed") return yield* e.stop("PR closed on GitHub");
        if (!p.changesRequested) continue;
        feedback = `GitHub review requested changes — ${p.changesRequested}`;
      } else if (answer.choice === "merge") {
        yield* guarded(who, `ready-${k}`, S.void, () => readyIfDraft(prRef));
        yield* guarded(who, `merge-${k}`, S.void, () => mergeIfOpen(cfg, prRef));
        const result: RunResult = { pr: pr.url, outcome: "merged", changes, commit: done.handoff.commit };
        return ctx.runtime === null ? result : yield* postMergeCheck(ctx, ctx.runtime, prRef, postMerge, result);
      } else if (answer.choice === "close") {
        yield* guarded(who, `close-${k}`, S.void, () => closePr(prRef));
        return yield* e.stop(`closed by reviewer: ${answer.reason ?? ""}`);
      } else {
        feedback = answer.reason ?? "";
      }
      changes++;
      if (changes > cfg.maxHumanRounds) return yield* e.stop(`more than ${cfg.maxHumanRounds} change rounds`);
      yield* acquire(who, `h${k}`, false);
      const comments = yield* guarded(who, `feedback-${k}`, S.string, io(async () => {
        const read = await d.github.readPr(prRef);
        return read.kind === "read" ? P.feedbackText(read.pr.comments) : `(could not read the PR comments: ${P.prFailureText(read)})`;
      }));
      const fixed = yield* runAgent(who, `fix-human-${k}`, {
        thread, returns: S.handoff, timeout: "2 hours",
        brief: ["A human reviewed the draft PR and requested changes:", "", feedback, "",
          "PR conversation and inline comments (may be empty):", "```", comments, "```",
          "Address them, commit, re-run verify, and submit the output again."].join("\n"),
      });
      done = yield* cycle(ctx, thread, fixed.value, k + 1);
      since = (yield* guarded(who, `push-${k}`, S.pushed, pushBranch())).at;
      yield* e.step(`slot-release-${k}`, S.void, () => releaseSlot(task.repo, runId));
      who.slot.isHeld = false;
    }
    return yield* e.stop("human gate: too many polls");
  }

  // Whatever ended the run (done, stop, error, cancel), this run's `pre` and `post` projects go and its runtime lock is given
  // back. Safe when the run never started anything: a stack that is already gone is a success, a lock it does not hold is left.
  function* endRuntime(task: Task, rt: PolicyModule.RuntimeSettings, runId: string): Flow<void> {
    const say = (line: string): Eff<void> => e.logInfo(`${task.id ?? task.title} runtime (run ${runId}): ${line}`);
    const named = d.runtime.instance();
    if (named.kind !== "instance") {
      yield* say(`end: nothing stopped, ${P.runtimeProblemText(named)}`);
    } else {
      for (const phase of ["pre", "post"] as const) {
        const project = P.runtimeProjectName(named.instance, phase, runId);
        if (project === null) {
          yield* say(`end: run id gives no project name`);
          continue;
        }
        const result = yield* e.promise(() => d.runtime.stop(project, { timeoutMinutes: rt.stopTimeoutMinutes }));
        yield* say(`end: project ${project} ${result.kind === "stopped" ? "stopped" : `stop ${result.kind}: ${P.runtimeProblemText(result)}`}`);
      }
    }
    if (yield* releaseRuntimeLock(task.repo, runId)) yield* say("end: runtime lock released");
  }

  // Slots are always released. Worktrees: reviewer/acceptance ones always go; the implementer's only
  // when the run completed (merged), so a stopped or cancelled run keeps its tree for inspection.
  function* onEnd(task: Task, end: { readonly id: string; readonly outcome: string }): Flow<void> {
    yield* runningEntry(task.repo).update(without(end.id));
    yield* queueEntry(task.repo).update(without(end.id));
    yield* startersEntry(task.repo).update(without(end.id));
    yield* reviewingEntry(task.repo).update(without(end.id));
    yield* e.signalAll("cf-slot");
    // Before the worktree and the stack go: an agent still running would work in them.
    const threads = yield* e.promise(() => d.threads.end(end.id));
    for (const line of threads.lines) yield* e.logInfo(`${task.id ?? task.title} ${line}`);
    const runtime = P.runtimeConfig(task.config);
    if (runtime.kind === "on") yield* endRuntime(task, runtime.settings, end.id);
    // The id is not in the payload when it was allocated; find the branch by the run's tag instead.
    const me = (yield* e.runs("cf")).find((r) => r.id === end.id);
    const id = task.id ?? me?.tags.find((t) => /^T-\d+$/.test(t));
    const base = id ? P.branchFor(id, task.title) : null;
    const branchPrefix = base === null ? null : `refs/heads/${end.outcome === "completed" ? base : `${base}--`}`;
    yield* e.promise(() => d.git.cleanup({ project: task.config.project, runId: end.id, branchPrefix }));
  }

  return { body, onEnd };
};
