// code-factory on T3 workflows — cf@2, cf@3 and cf@4. Design, plan, status: docs/design/t3-workflows.md.
// Operator guide: docs/guides/t3-workflows.md. Deployed to ~/.t3/workflows by `make t3.deploy`.
//
//   slot → discuss ⟲ spec gate → plan ⟲ plan gate → implement
//     → cycle [rebase → verify(+e2e) ⟲ fix → review ⟲ fix → acceptance ⟲ fix]
//     → draft PR → human gate: merge | changes (ask or GitHub "changes requested") | close
//
// cf@3 adds, on top of that, only these (L54):
//   - before its start slot, every run waits while `cf/hold/<repo>` is set;
//   - `yolo: true` in the repo config: spec/plan gates act as auto, and instead of the human gate
//     draft PR → ready → checks wait → merge | fix round | human gate (pending) → live test
//     (`postMerge.command`) → on failure revert PR + repo hold + stop.
//   - `budgetUsd` in the repo config (L55): with a limit set, a `<n>/budget?` step before each agent
//     step stops the run over `perTask` or pauses everything until local midnight over `perDay`.
//     Both null (default): no such step.
// cf@4 is cf@3 with one change (L57): the pause is a `cf-pause` wait that `cf unpause` signals, not a
// sized sleep (steps `<n>/pause-check-K`, `<n>/pause-wait-K` instead of `<n>/pause?`, `<n>/paused`).
// cf@2 and cf@3 stay registered until their runs end, with exactly their old steps; see `cfBodyFor`.
//
// Also here: cf-watch (alerts and reminders) and cf-debt (debt feeder).
import { execFile } from "node:child_process";
import { existsSync, readdirSync, readFileSync, rmSync, statfsSync, statSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { fileURLToPath } from "node:url";

// Policy is loaded with the file's mtime in the URL: a static import is cached by the T3 loader and
// a lib/ change would need a server restart. `make t3.deploy` stamps cf.ts so the loader re-runs it.
const POLICY = fileURLToPath(new URL("./lib/policy.ts", import.meta.url));
const policyModule = (await import(`./lib/policy.ts?v=${statSync(POLICY).mtimeMs}`)) as typeof import("./lib/policy.ts");
const {
  branchFor, bullets, changesRequestedSince, cut, debtTitle, debtToStart,
  effectiveGateMode, fill, FIRST_ID_COUNTER, gateDecision, holdRecord, holdTransition, isHeld, isLiveStatus,
  isReviewCapReached, isSameModel, isSha, isUsageLimit, liveDirName, liveTail, nextRunning, pauseRemainingMinutes,
  pauseWaitMinutes, mergeOutcome, pickRevertPr, shellArgs, revertArgs, slugify, tail, taskId, withId, withoutId, yoloSettings, checksVerdict,
  budgetNote, budgetPauseReason, budgetSettings, budgetStopReason, budgetVerdict, isBudgetOn, laterPause, nextLocalMidnight,
} = policyModule;
const WATCH = fileURLToPath(new URL("./lib/watch.ts", import.meta.url));
const watchModule = (await import(`./lib/watch.ts?v=${statSync(WATCH).mtimeMs}`)) as typeof import("./lib/watch.ts");
const {
  alertSettings, attemptNote, deliveryOutcome, diskRecord, diskTransition, formatDisk, formatHold, formatImageStale,
  formatLoadFailure, formatNewQuestion, formatPause, formatPaused, formatReminders, formatStopped, isImageStale,
  isRecentlyEnded, ledgerKey, parseEvery, parseLoadFailures, parseQuestions, pauseRecord, pauseTransition,
  remindersFor, TELEGRAM_LIMIT,
} = watchModule;
// The transcript reader gets the policy module as an argument, so one reload covers both files.
const SPEND = fileURLToPath(new URL("./lib/spend.ts", import.meta.url));
const { CLAUDE_PROJECTS, readSpend, spendSettings } =
  (await import(`./lib/spend.ts?v=${statSync(SPEND).mtimeMs}`)) as typeof import("./lib/spend.ts");
type PrReview = import("./lib/policy.ts").PrReview;
type Attempt = import("./lib/watch.ts").Attempt;
type AlertSettings = import("./lib/watch.ts").AlertSettings;
type OpenQuestion = import("./lib/watch.ts").OpenQuestion;
type PostMergeSettings = import("./lib/policy.ts").PostMerge;
type BudgetSettings = import("./lib/policy.ts").Budget;

const { workflow, agent, ask, step, wait, sleep, title, tags, stop, skip, store, signalAll, runs, start,
  pullRequests, every, Tick } = T3;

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
// cf@2's payload, unchanged. cf@3 adds three optional fields (a config without them is cf@2's).
const RepoConfig = Schema.Struct(repoFields);
const RepoConfigV3 = Schema.Struct({
  ...repoFields,
  yolo: Schema.optional(Schema.Boolean),
  postMerge: Schema.optional(Schema.Struct({
    command: Schema.optional(Schema.NullOr(Schema.String)),
    timeoutMinutes: Schema.optional(Schema.Number),
  })),
  budgetUsd: Schema.optional(Schema.Struct({
    perTask: Schema.optional(Schema.NullOr(Schema.Number)),
    perDay: Schema.optional(Schema.NullOr(Schema.Number)),
  })),
});

// The payload carries the full repo config, so a run keeps the settings it started with.
const taskFields = {
  repo: Schema.String,
  id: Schema.optional(Schema.String), // allocated from the store when missing
  title: Schema.String,
  brief: Schema.String,
  source: Schema.optional(Schema.String), // "debt:<path>" for fed tasks
};
const Task = Schema.Struct({ ...taskFields, config: RepoConfig });
const TaskV3 = Schema.Struct({ ...taskFields, config: RepoConfigV3 });
type TaskT = typeof TaskV3.Type;
type Cfg = typeof RepoConfigV3.Type;

const Spec = Schema.Struct({
  goal: Schema.String,
  acceptance: Schema.Array(Schema.String),
  ambiguity: Schema.Number,
  questions: Schema.Array(Schema.String),
  e2e: Schema.String,
});
type SpecT = typeof Spec.Type;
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
type HandoffT = typeof Handoff.Type;
const Rebase = Schema.Struct({ ok: Schema.Boolean, onto: Schema.String, detail: Schema.String });
const Check = Schema.Struct({ ok: Schema.Boolean, reason: Schema.String, head: Schema.String, tail: Schema.String });
type CheckT = typeof Check.Type;
const Review = Schema.Struct({
  verdict: Schema.Literals(["approve", "changes"]),
  goalMet: Schema.Boolean,
  issues: Schema.Array(Schema.String),
});
type ReviewT = typeof Review.Type;
const Acceptance = Schema.Struct({
  passed: Schema.Boolean,
  results: Schema.Array(Schema.Struct({ criterion: Schema.String, met: Schema.Boolean, evidence: Schema.String })),
});
type AcceptanceT = typeof Acceptance.Type;
const Pr = Schema.Struct({ url: Schema.String, created: Schema.Boolean });
const Pushed = Schema.Struct({ at: Schema.String, log: Schema.String });
const PrPoll = Schema.Struct({ state: Schema.String, changesRequested: Schema.NullOr(Schema.String) });
const Prompts = Schema.Record(Schema.String, Schema.String);
const Live = Schema.Struct({ ok: Schema.Boolean, head: Schema.String, tail: Schema.String });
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

// ---------- pure helpers (the rest are in lib/policy.ts) ----------

const specText = (s: SpecT) =>
  [`Goal: ${s.goal}`, "Acceptance:", bullets(s.acceptance), `E2E: ${s.e2e}`].join("\n");

// ---------- I/O helpers (only ever run inside step / onEnd) ----------

type Out = { code: number; out: string };
const run = (cmd: string, args: ReadonlyArray<string>, cwd: string, timeoutMin = 45) =>
  Effect.promise(
    () =>
      new Promise<Out>((resolve) => {
        execFile(cmd, [...args], { cwd, maxBuffer: 64 * 1024 * 1024, timeout: timeoutMin * 60 * 1000 },
          (error, stdout, stderr) => {
            const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
            resolve({ code, out: `${stdout}${stderr}` });
          });
      }),
  );
const must = (what: string, o: Out) =>
  o.code === 0 ? Effect.succeed(o.out) : Effect.die(new Error(`${what} failed: ${tail(o.out, 800)}`));

const loadPrompts = Effect.sync(() => {
  const dir = `${DIR}prompts/`;
  const out: Record<string, string> = {};
  for (const f of readdirSync(dir)) if (f.endsWith(".md")) out[f.slice(0, -3)] = readFileSync(dir + f, "utf8");
  return out;
});
const loadRepos = Effect.sync(() => {
  const dir = `${DIR}config/repos/`;
  return readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => ({
    repo: f.slice(0, -5),
    raw: JSON.parse(readFileSync(dir + f, "utf8")) as Record<string, unknown>,
  }));
});

// Store layout (all under cf/): ids counter, pause switch, per-repo slot sets, alert ledger, debt ledger.
const idCounter = store.entry("cf/next-id", Schema.Number);
const pauseEntry = store.entry("cf/pause", Schema.Struct({ until: Schema.String, reason: Schema.String }));
const RunIds = Schema.Array(Schema.String);
const runningEntry = (repo: string) => store.entry(`cf/slots/${repo}/running`, RunIds);
const reviewingEntry = (repo: string) => store.entry(`cf/slots/${repo}/reviewing`, RunIds);
const orEmpty = (cur: Option.Option<ReadonlyArray<string>>) => Option.getOrElse(cur, () => [] as ReadonlyArray<string>);
const without = (id: string) => (cur: Option.Option<ReadonlyArray<string>>) => withoutId(orEmpty(cur), id);

const HOLD_PREFIX = "cf/hold/";
const holdEntry = (repo: string) => store.entry(`${HOLD_PREFIX}${repo}`, Hold);

const allocateId = idCounter.update((cur) => Option.getOrElse(cur, () => FIRST_ID_COUNTER) + 1).pipe(
  Effect.map((n) => taskId(Option.getOrElse(n, () => FIRST_ID_COUNTER + 1) - 1)),
);

// Live cf runs (anything not ended), used to drop slots held by runs that are gone.
const liveCfRuns = Effect.map(runs({ workflow: "cf" }), (rs) =>
  new Set(rs.filter((r) => isLiveStatus(r.status)).map((r) => r.id)));

const tryAcquire = (repo: string, runId: string, cfg: Cfg, checkReview: boolean) =>
  Effect.gen(function* () {
    const live = yield* liveCfRuns;
    const reviewing = orEmpty(yield* reviewingEntry(repo).get);
    if (checkReview && isReviewCapReached(reviewing, live, runId, cfg.wipReviewCap)) return false;
    const next = yield* runningEntry(repo).update((cur) => nextRunning(orEmpty(cur), live, runId, cfg.maxRunning));
    return orEmpty(next).includes(runId);
  });

const releaseSlot = (repo: string, runId: string) =>
  Effect.gen(function* () {
    yield* runningEntry(repo).update(without(runId));
    yield* signalAll({ channel: "cf-slot" }, null);
  });
const markReviewing = (repo: string, runId: string, on: boolean) =>
  Effect.gen(function* () {
    yield* reviewingEntry(repo).update((cur) => (on ? withId : withoutId)(orEmpty(cur), runId));
    if (!on) yield* signalAll({ channel: "cf-slot" }, null);
  });

const pauseMinutes = Effect.map(pauseEntry.get, (p) => pauseRemainingMinutes(Option.getOrNull(p), Date.now()));
const setPause = (minutes: number, reason: string) =>
  pauseEntry.set({ until: new Date(Date.now() + minutes * 60000).toISOString(), reason });

// cf@3 spend limits (L55): the task's and today's spend from the Claude transcripts. A day over its
// limit sets the global pause until the next local midnight (an existing later pause stays).
const checkBudget = (id: string, limits: BudgetSettings) =>
  Effect.gen(function* () {
    const now = Date.now();
    const { timeZone, prices } = spendSettings(policyModule, watchModule, `${DIR}config`);
    const isDayNeeded = limits.perDay !== null;
    const spend = readSpend(policyModule, { root: CLAUDE_PROJECTS, now, timeZone, prices, taskIds: [id], isDayNeeded });
    const taskUsd = spend.tasks[id] ?? 0;
    const dayUsd = isDayNeeded ? spend.dayUsd : 0;
    const verdict = budgetVerdict(limits, taskUsd, dayUsd);
    if (verdict === "pause-day") {
      const until = nextLocalMidnight(now, timeZone);
      const current = Option.getOrNull(Option.map(yield* pauseEntry.get, (v) => v.until));
      if (laterPause(current, until) === until) {
        yield* pauseEntry.set({ until, reason: `${budgetPauseReason(dayUsd, limits.perDay as number)}; until ${until}` });
      }
    }
    return { taskUsd, dayUsd, verdict, note: budgetNote(spend.unknownModels) };
  });

const rebaseAt = (cfg: Cfg, h: HandoffT) =>
  Effect.gen(function* () {
    const cwd = h.worktreePath;
    yield* must("fetch", yield* run("git", ["fetch", "origin", cfg.baseRef], cwd));
    const onto = (yield* run("git", ["rev-parse", `origin/${cfg.baseRef}`], cwd)).out.trim();
    const r = yield* run("git", ["rebase", `origin/${cfg.baseRef}`], cwd);
    if (r.code === 0) return { ok: true, onto, detail: tail(r.out, 400) };
    const conflicts = (yield* run("git", ["diff", "--name-only", "--diff-filter=U"], cwd)).out.trim();
    yield* run("git", ["rebase", "--abort"], cwd);
    return { ok: false, onto, detail: conflicts || tail(r.out, 1500) };
  });

const verifyAt = (cfg: Cfg, h: HandoffT) =>
  Effect.gen(function* () {
    const cwd = h.worktreePath;
    const head = (yield* run("git", ["rev-parse", "HEAD"], cwd)).out.trim();
    const dirty = yield* run("git", ["status", "--porcelain"], cwd);
    if (dirty.code !== 0) return { ok: false, reason: "not a git worktree", head, tail: tail(dirty.out) };
    if (dirty.out.trim() !== "") return { ok: false, reason: "uncommitted changes", head, tail: tail(dirty.out) };
    const ahead = yield* run("git", ["rev-list", "--count", `origin/${cfg.baseRef}..HEAD`], cwd);
    if (ahead.out.trim() === "0") return { ok: false, reason: "no commits on the branch", head, tail: "" };
    const v = yield* run("sh", shellArgs(cfg.verifyCommand, process.env.PATH), cwd);
    return { ok: v.code === 0, reason: v.code === 0 ? "verify passed" : `verify exit ${v.code}`, head, tail: tail(v.out) };
  });

const e2eAt = (cfg: Cfg, h: HandoffT) =>
  Effect.gen(function* () {
    const head = (yield* run("git", ["rev-parse", "HEAD"], h.worktreePath)).out.trim();
    const v = yield* run("sh", shellArgs(cfg.e2eCommand ?? "true", process.env.PATH), h.worktreePath, 60);
    return { ok: v.code === 0, reason: v.code === 0 ? "e2e passed" : `e2e exit ${v.code}`, head, tail: tail(v.out) };
  });

const pushAt = (branch: string, h: HandoffT) =>
  Effect.gen(function* () {
    const out = yield* must("push",
      yield* run("git", ["push", "--force-with-lease", "-u", "origin", `HEAD:${branch}`], h.worktreePath));
    return { at: new Date().toISOString(), log: tail(out, 400) };
  });

const prNumber = (url: string) => url.split("/").pop() ?? "";
const prFeedback = (cfg: Cfg, url: string) =>
  Effect.gen(function* () {
    const conv = yield* run("gh", ["pr", "view", url, "--comments"], cfg.project);
    const inline = yield* run("gh", ["api", `repos/{owner}/{repo}/pulls/${prNumber(url)}/comments`,
      "--jq", '.[] | "\\(.path):\\(.line // .original_line) \\(.user.login): \\(.body)"'], cfg.project);
    return tail(`${conv.out}\n--- inline ---\n${inline.out}`, 6000);
  });
// PR state plus the newest "changes requested" review submitted after `since`, if any.
const pollPr = (cfg: Cfg, url: string, since: string) =>
  Effect.gen(function* () {
    const o = yield* run("gh", ["pr", "view", url, "--json", "state,reviews"], cfg.project);
    if (o.code !== 0) return { state: "unknown", changesRequested: null };
    const d = JSON.parse(o.out) as { state: string; reviews: ReadonlyArray<PrReview> };
    return { state: d.state.toLowerCase(), changesRequested: changesRequestedSince(d.reviews, since) };
  });

// Names and links of the PR's checks that are not green, for the implementer's fix brief.
const failingChecks = (cfg: Cfg, url: string) =>
  Effect.gen(function* () {
    const o = yield* run("gh", ["pr", "checks", url, "--json", "name,state,link"], cfg.project);
    if (o.out.trim() === "") return "(gh pr checks gave no output)";
    return tail(o.out, 4000);
  });

// `ready` and `merge` re-run after a replay; GitHub refuses both a second time, so look first.
const prField = (cfg: Cfg, url: string, field: string, jq: string = field) =>
  Effect.map(run("gh", ["pr", "view", url, "--json", field, "-q", `.${jq}`], cfg.project), (o) => o.out.trim());
const readyIfDraft = (cfg: Cfg, pr: { project: string; url: string }) =>
  Effect.gen(function* () {
    if ((yield* prField(cfg, pr.url, "isDraft")) === "false") return;
    yield* pullRequests.act(pr, "ready");
  });
const mergeIfOpen = (cfg: Cfg, pr: { project: string; url: string }) =>
  Effect.gen(function* () {
    if ((yield* prField(cfg, pr.url, "state")) === "MERGED") return;
    yield* pullRequests.act(pr, "merge", { mergeMethod: cfg.mergeMethod });
  });

// The PR as GitHub sees it after a refused merge: input of `mergeOutcome`. GitHub computes
// mergeability lazily, so read until `mergeable` is known (6 reads, 10 s apart) and return the last read.
const mergeStateOf = (cfg: Cfg, url: string) =>
  Effect.gen(function* () {
    let last = "";
    for (let i = 0; i < 6; i++) {
      if (i > 0) yield* run("sleep", ["10"], cfg.project);
      last = (yield* run("gh", ["pr", "view", url, "--json", "mergeable,mergeStateStatus,state"], cfg.project)).out.trim();
      if (!/"mergeable"\s*:\s*"UNKNOWN"/i.test(last)) return last;
    }
    return last;
  });

const liveDir = (runId: string) => `${tmpdir()}/${liveDirName(runId)}`;
const dropWorktree = (project: string, dir: string) =>
  Effect.gen(function* () {
    yield* run("git", ["worktree", "remove", "--force", dir], project);
    yield* Effect.sync(() => rmSync(dir, { recursive: true, force: true }));
    yield* run("git", ["worktree", "prune"], project);
  });

// The post-merge command in a fresh detached worktree of origin/<base>. Safe to run twice: the
// directory is derived from the run id and removed first (the command's own deploy may reload T3,
// which interrupts this step and runs it again).
const liveAt = (cfg: Cfg, runId: string, pm: PostMergeSettings) =>
  Effect.gen(function* () {
    const dir = liveDir(runId);
    yield* dropWorktree(cfg.project, dir);
    yield* must("fetch", yield* run("git", ["fetch", "origin", cfg.baseRef], cfg.project));
    yield* must("worktree add", yield* run("git", ["worktree", "add", "--detach", dir, `origin/${cfg.baseRef}`], cfg.project));
    const head = (yield* run("git", ["rev-parse", "HEAD"], dir)).out.trim();
    const v = yield* run("sh", shellArgs(pm.command ?? "true", process.env.PATH), dir, pm.timeoutMinutes);
    yield* dropWorktree(cfg.project, dir);
    return { ok: v.code === 0, head, tail: liveTail(v.out) };
  });

// A revert PR when `pullRequests.act(pr, "revert")` is not available: `git revert` of the merge
// commit on cf/<id>-revert, then a ready (not draft) PR. A re-run finds the PR it made.
const revertByGit = (cfg: Cfg, runId: string, prUrl: string, id: string, title: string) =>
  Effect.gen(function* () {
    const branch = `cf/${id}-revert`;
    const existing = yield* run("gh", ["pr", "view", branch, "--json", "url", "-q", ".url"], cfg.project);
    if (existing.code === 0 && existing.out.trim().startsWith("http")) return existing.out.trim();
    const sha = yield* prField(cfg, prUrl, "mergeCommit", "mergeCommit.oid");
    if (!isSha(sha)) return yield* Effect.die(new Error("revert: the PR has no merge commit"));
    const dir = `${liveDir(runId)}-revert`;
    yield* dropWorktree(cfg.project, dir);
    yield* must("fetch", yield* run("git", ["fetch", "origin", cfg.baseRef], cfg.project));
    yield* must("worktree add", yield* run("git", ["worktree", "add", "-B", branch, dir, `origin/${cfg.baseRef}`], cfg.project));
    const parents = (yield* run("git", ["rev-list", "--parents", "-n", "1", sha], dir)).out.trim().split(/\s+/).length - 1;
    yield* must("git revert", yield* run("git", [...revertArgs(sha, parents)], dir));
    yield* must("push", yield* run("git", ["push", "--force-with-lease", "-u", "origin", `HEAD:${branch}`], dir));
    const made = yield* must("gh pr create", yield* run("gh", ["pr", "create", "--base", cfg.baseRef, "--head", branch,
      "--title", `Revert ${id}: ${title}`, "--body", `Reverts ${prUrl} (code-factory live test failed after the merge).`], dir));
    yield* dropWorktree(cfg.project, dir);
    yield* run("git", ["branch", "-D", branch], cfg.project);
    return made.trim().split("\n").filter((l) => l.startsWith("http")).pop() ?? made.trim();
  });

// GitHub creates the revert PR asynchronously: look a few times for the open one that reverts `prUrl`.
const findRevertPr = (cfg: Cfg, prUrl: string, prTitle: string) =>
  Effect.gen(function* () {
    for (let i = 0; i < 6; i++) {
      if (i > 0) yield* run("sleep", ["10"], cfg.project);
      const o = yield* run("gh", ["pr", "list", "--state", "open", "--search", "Revert in:title", "--limit", "30",
        "--json", "url,title,body"], cfg.project);
      const url = o.code === 0 ? pickRevertPr(o.out, prNumber(prUrl), prTitle) : null;
      if (url !== null) return url;
    }
    return null;
  });

// ---------- body building blocks ----------

type Thread = Parameters<typeof agent>[1] extends { thread?: infer T } ? T : never;
type AgentOpts = Parameters<typeof agent>[1];

// Every agent call goes through here: honours the pause switch, turns a usage-limit failure into
// a global pause + retry, and asks a person (retry / stop) on any other failure.
// `budget` is set only on cf@3 with a limit in the repo config: then each agent step is preceded by
// a `<n>/budget?` step. Without it the steps are cf@2's.
// `isPauseWakeable` (cf@4, L57): the pause is a `cf-pause` wait that `cf unpause` signals; cf@2 and cf@3
// keep their sized sleep.
type Who = { label: string; id: string; budget: BudgetSettings | null; isPauseWakeable: boolean };

// cf@4 (L57): while the pause is on, wait on `cf-pause` (at most PAUSE_RECHECK_MINUTES) and re-read it.
// `cf unpause` signals every run waiting here, so a sleeping run goes on at once.
const awaitPauseEnd = Effect.fn(function* (n: string) {
  for (let i = 1; ; i++) {
    const left = yield* step(`${n}/pause-check-${i}`, { returns: Schema.Number }, pauseMinutes);
    if (left === 0) return;
    const woke = yield* wait(`${n}/pause-wait-${i}`, {
      channel: "cf-pause", timeout: `${pauseWaitMinutes(left)} minutes`, returns: Schema.Null,
    });
    yield* Effect.logInfo(Option.isSome(woke)
      ? `${n}: pause wait woken by a signal, re-checking`
      : `${n}: pause wait timed out, re-checking`);
  }
});
const runAgent = Effect.fn(function* <A>(who: Who, name: string, opts: AgentOpts & { returns?: Schema.Schema<A> }) {
  const { label } = who;
  let current: AgentOpts = opts;
  for (let a = 1; ; a++) {
    const n = a === 1 ? name : `${name}#${a}`;
    if (who.budget !== null) {
      const b = yield* step(`${n}/budget?`, { returns: BudgetCheck }, checkBudget(who.id, who.budget));
      if (b.verdict === "stop-task") return yield* stop(budgetStopReason(b.taskUsd, who.budget.perTask as number));
    }
    if (who.isPauseWakeable) yield* awaitPauseEnd(n);
    else {
      const pausedFor = yield* step(`${n}/pause?`, { returns: Schema.Number }, pauseMinutes);
      if (pausedFor > 0) yield* sleep(`${n}/paused`, `${pausedFor} minutes`);
    }
    const res = yield* agent.try(n, current);
    if (res.outcome === "done") return { value: res.value as A, thread: res.thread };
    // Continue the thread that failed rather than open a second one (a new worktree would clash).
    if (res.thread) current = { thread: res.thread, brief: opts.brief, returns: opts.returns, timeout: opts.timeout } as AgentOpts;
    if (isUsageLimit(res.reason)) {
      yield* step(`${n}/limit`, { returns: Schema.Void }, setPause(60, `${label}: ${res.reason}`.slice(0, 300)));
      continue;
    }
    const ans = yield* ask(`${n}/failed`, {
      title: `${label}: agent step ${name} failed`,
      kind: "failure",
      choices: [{ value: "retry", description: "Run the step again" }, { value: "stop", description: "Stop the task" }],
      data: { reason: res.reason },
      timeout: "3 days",
    });
    if (Option.isNone(ans) || ans.value.choice === "stop") return yield* stop(`agent ${name} failed: ${res.reason}`);
  }
});

const acquire = Effect.fn(function* (task: TaskT, runId: string, phase: string, checkReview: boolean) {
  for (let i = 1; ; i++) {
    const got = yield* step(`slot-${phase}-${i}`, { returns: Schema.Boolean },
      tryAcquire(task.repo, runId, task.config, checkReview));
    if (got) return;
    yield* wait(`slot-${phase}-${i}/wait`, { channel: "cf-slot", timeout: "10 minutes", returns: Schema.Null });
  }
});

// cf@3: a run does not take its start slot while the repo is held (a failed live test sets it).
const awaitHold = Effect.fn(function* (repo: string) {
  for (let i = 1; ; i++) {
    const held = yield* step(`hold-check-${i}`, { returns: Schema.Boolean },
      Effect.map(holdEntry(repo).get, (h) => isHeld(Option.getOrNull(h))));
    if (!held) return;
    yield* wait(`hold-check-${i}/wait`, { channel: "cf-hold", timeout: "10 minutes", returns: Schema.Null });
  }
});

// A gate on a stage's output: auto passes when ambiguity is low and nothing is asked; otherwise a
// person approves, answers (revise), or closes. Returns the final value and the answers given.
const gate = Effect.fn(function* <A extends { ambiguity: number; questions?: ReadonlyArray<string> }>(
  who: Who, stage: string, mode: "human" | "auto" | "none", maxAmbiguity: number,
  first: A, thread: Thread, returns: Schema.Schema<A>, show: (a: A) => string,
) {
  const { label } = who;
  let value = first;
  const answers: string[] = [];
  for (let n = 1; n <= 5; n++) {
    if (gateDecision(mode, value.ambiguity, value.questions ?? [], maxAmbiguity) === "pass") return { value, answers };
    const ans = yield* ask(`${stage}-gate-${n}`, {
      title: `${label}: approve the ${stage}?`,
      kind: stage,
      choices: [
        { value: "approve", description: `Go on with this ${stage}` },
        { value: "revise", description: "Answer the questions / ask for changes", requireReason: true },
        { value: "close", description: "Drop the task" },
      ],
      data: { [stage]: value, text: show(value) },
      timeout: "7 days",
    });
    if (Option.isNone(ans)) return yield* stop(`${stage} gate: no answer in 7 days`);
    if (ans.value.choice === "approve") return { value, answers };
    if (ans.value.choice === "close") return yield* stop(`closed at the ${stage} gate: ${ans.value.reason ?? ""}`);
    answers.push(ans.value.reason ?? "");
    value = (yield* runAgent(who, `${stage}-revise-${n}`, {
      thread, returns, timeout: "1 hour",
      brief: `A human answered at the ${stage} gate:\n\n${ans.value.reason ?? ""}\n\nRevise the ${stage} and submit it again.`,
    })).value as A;
    mode = "auto"; // after a human answer, a clear revision passes without asking again
  }
  return yield* stop(`${stage} gate: no approval after 5 rounds`);
});

type Ctx = { task: TaskT; cfg: Cfg; id: string; who: Who; branch: string; spec: SpecT; prompts: Record<string, string> };

// One cycle: rebase → verify (+e2e) ⟲ fix → review ⟲ fix → acceptance ⟲ fix. `c` keeps names unique.
const cycle = Effect.fn(function* (ctx: Ctx, thread: Thread, start: HandoffT, c: number) {
  const { cfg, who, branch, prompts } = ctx;
  let h = start;
  let review: ReviewT | undefined;
  let accept: AcceptanceT | null = null;
  let rounds = 0;
  const fix = (name: string, brief: string) =>
    Effect.map(runAgent(who, name, { thread, returns: Handoff, timeout: "1 hour", brief }), (r) => r.value as HandoffT);

  for (let r = 1; r <= cfg.maxReviewRounds; r++) {
    rounds = r;
    for (let i = 1; ; i++) {
      const k = `${c}-${r}-${i}`;
      const rb = yield* step(`rebase-${k}`, { returns: Rebase }, rebaseAt(cfg, h));
      let failed: CheckT | null = null;
      if (rb.ok) {
        const v = yield* step(`verify-${k}`, { returns: Check }, verifyAt(cfg, h));
        failed = v.ok ? null : v;
        if (v.ok && cfg.e2eCommand) {
          const e = yield* step(`e2e-${k}`, { returns: Check }, e2eAt(cfg, h));
          failed = e.ok ? null : e;
        }
        if (!failed) break;
      }
      if (i > cfg.maxVerifyFixes) return yield* stop(`still failing after ${cfg.maxVerifyFixes} fixes: ${rb.ok ? failed?.reason : `rebase conflicts ${rb.detail}`}`);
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
      runtimeMode: "full-access", timeout: "1 hour", returns: Review,
      workspace: { type: "worktree", baseRef: branch, branch: `${branch}--review-${c}-${r}` },
      brief: fill(prompts.review, {
        id: ctx.id, title: ctx.task.title, brief: ctx.task.brief, spec: specText(ctx.spec), branch,
        baseRef: cfg.baseRef, verifyCommand: cfg.verifyCommand, summary: h.summary,
      }),
    })).value as ReviewT;
    if (review.verdict !== "approve") {
      if (r === cfg.maxReviewRounds) return yield* stop(`review still requests changes after ${r} rounds: ${review.issues.join("; ")}`);
      h = yield* fix(`fix-review-${c}-${r}`, ["An independent reviewer requested changes:", bullets(review.issues),
        "Address them (or explain in the summary why one is wrong), commit, re-run verify, submit again."].join("\n"));
      continue;
    }
    if (!cfg.acceptance) break;
    accept = (yield* runAgent(who, `accept-${c}-${r}`, {
      project: cfg.project, title: `${ctx.id} acceptance ${c}.${r} ${ctx.task.title}`, model: cfg.reviewer,
      runtimeMode: "full-access", timeout: "1 hour", returns: Acceptance,
      workspace: { type: "worktree", baseRef: branch, branch: `${branch}--accept-${c}-${r}` },
      brief: fill(prompts.acceptance, { id: ctx.id, title: ctx.task.title, branch, baseRef: cfg.baseRef, acceptance: bullets(ctx.spec.acceptance) }),
    })).value as AcceptanceT;
    if (accept.passed) break;
    if (r === cfg.maxReviewRounds) return yield* stop(`acceptance still failing after ${r} rounds`);
    h = yield* fix(`fix-accept-${c}-${r}`, ["Acceptance checks failed:",
      bullets(accept.results.filter((x) => !x.met).map((x) => `${x.criterion} — ${x.evidence}`)),
      "Fix them, commit, re-run verify, and submit the output again."].join("\n"));
  }
  return { handoff: h, review: review as ReviewT, accept, rounds };
});

// ---------- cf@2, cf@3 and cf@4 ----------

// One body for all versions; `version` is the only switch: `isV3` (cf@3 and later) and, for the pause
// wait, `isPauseWakeable` (cf@4 only, L57); cf@4 is cf@3 except for those pause steps. With isV3 false (cf@2) the body is cf@2's,
// step for step: same names, kinds, order and result schemas, `yolo` and `postMerge` ignored (cf@2's
// payload schema does not even carry them). With isV3 true everything new sits behind two guards:
// `awaitHold` (steps `hold-check-N`, any repo config) and `isYolo` (a config with `yolo: true`, steps
// `yolo-*`). So a cf@3 run of a config without `yolo` differs from cf@2 only by the `hold-check-N` steps.
// The T3 run context gives the body only the run id, not its version, hence the flag.
// Do not rename, reorder or re-type a step of a version that still has runs (`cf ls`).
const cfBodyFor = (version: 2 | 3 | 4) => Effect.fn(function* (task: TaskT, runCtx: { id: string }) {
  const isV3 = version >= 3;
  const cfg = task.config;
  const runId = runCtx.id;
  const { isYolo: yoloOn, postMerge } = yoloSettings(cfg);
  const isYolo = isV3 && yoloOn;
  const id = task.id ?? (yield* step("id", { returns: Schema.String }, allocateId));
  const label = `${id} ${task.title}`;
  const budget = isV3 ? budgetSettings(cfg) : null;
  const who: Who = { label, id, budget: budget !== null && isBudgetOn(budget) ? budget : null, isPauseWakeable: version === 4 };
  yield* title(label);
  yield* tags(["cf", task.repo, id, ...(task.source ? ["debt"] : [])]);
  if (isSameModel(cfg.implementer, cfg.reviewer)) return yield* stop("reviewer must use a different model than the implementer");
  const branch = branchFor(id, task.title);
  const prompts = yield* step("prompts", { returns: Prompts }, loadPrompts); // pinned per run, like cf
  const rules = prompts.rules;

  if (isV3) yield* awaitHold(task.repo);
  yield* acquire(task, runId, "start", true);

  // discuss → spec gate
  const disc = yield* runAgent(who, "discuss", {
    project: cfg.project, title: `${id} ${task.title}`, model: cfg.implementer, runtimeMode: "full-access",
    workspace: { type: "worktree", baseRef: `origin/${cfg.baseRef}`, branch, startFromOrigin: true },
    timeout: "1 hour", returns: Spec,
    brief: fill(prompts.discuss, { id, title: task.title, brief: task.brief, maxAmbiguity: String(cfg.autoGateMaxAmbiguity), rules }),
  });
  const thread = disc.thread;
  const specGate = yield* gate(who, "spec", effectiveGateMode(cfg.specGate, isYolo), cfg.autoGateMaxAmbiguity, disc.value as SpecT, thread, Spec,
    (s: SpecT) => [specText(s), "Questions:", bullets(s.questions), `Ambiguity: ${s.ambiguity}`].join("\n"));
  const spec = specGate.value as SpecT;
  const answers = specGate.answers.length ? `\nHuman answers so far:\n${bullets(specGate.answers)}\n` : "";

  // plan → plan gate
  let planAnswers: string[] = [];
  if (cfg.planGate !== "none") {
    const plan = yield* runAgent(who, "plan", { thread, returns: Plan, timeout: "1 hour", brief: fill(prompts.plan, { answers, rules }) });
    const pg = yield* gate(who, "plan", effectiveGateMode(cfg.planGate, isYolo), cfg.autoGateMaxAmbiguity, plan.value as typeof Plan.Type, thread, Plan,
      (p: typeof Plan.Type) => ["Steps:", bullets(p.steps), "Files:", bullets(p.files), "Risks:", bullets(p.risks)].join("\n"));
    planAnswers = pg.answers;
  }
  const allAnswers = [...specGate.answers, ...planAnswers];

  const impl = yield* runAgent(who, "implement", {
    thread, returns: Handoff, timeout: "2 hours",
    brief: fill(prompts.implement, {
      id, title: task.title, verifyCommand: cfg.verifyCommand, rules,
      answers: allAnswers.length ? `\nHuman answers:\n${bullets(allAnswers)}\n` : "",
    }),
  });
  const ctx: Ctx = { task, cfg, id, who, branch, spec, prompts };
  let done = yield* cycle(ctx, thread, impl.value as HandoffT, 1);

  const pr = yield* step("publish-pr", { returns: Pr }, Effect.gen(function* () {
    const h = done.handoff;
    yield* pushAt(branch, h);
    const existing = yield* run("gh", ["pr", "view", branch, "--json", "url", "-q", ".url"], h.worktreePath);
    if (existing.code === 0 && existing.out.trim().startsWith("http")) return { url: existing.out.trim(), created: false };
    const acc = done.accept ? `Acceptance (${cfg.reviewer.model}): ${done.accept.passed ? "all met" : "FAILED"}\n${bullets(done.accept.results.map((x) => `${x.met ? "✅" : "❌"} ${x.criterion}`))}` : "";
    const body = [`code-factory task ${id} (T3 workflow \`cf@${version}\`).`, "", "## Spec", specText(spec), "", "## Summary", h.summary, "",
      `Verify: \`${cfg.verifyCommand}\` passed at ${h.commit}.${cfg.e2eCommand ? ` E2E: \`${cfg.e2eCommand}\` passed.` : ""}`,
      `AI review (${cfg.reviewer.model}): ${done.review.verdict} after ${done.rounds} round(s).`, acc, "",
      "🤖 Generated with [Claude Code](https://claude.com/claude-code)"].join("\n");
    const made = yield* must("gh pr create", yield* run("gh", ["pr", "create", "--draft", "--base", cfg.baseRef,
      "--head", branch, "--title", `${id}: ${task.title}`, "--body", body], h.worktreePath));
    const url = made.trim().split("\n").filter((l) => l.startsWith("http")).pop() ?? made.trim();
    return { url, created: true };
  }));
  const prRef = { project: cfg.project, url: pr.url };
  let since = yield* step("pushed-at-0", { returns: Schema.String }, Effect.sync(() => new Date().toISOString()));

  // YOLO (L54), instead of the human gate. Returns the run's result when it ended here (merged,
  // merged elsewhere), null to fall back to the human gate (checks still pending, or timed out, or
  // GitHub refused the merge for a reason other than a conflict: `mergeRefusal` holds its message).
  // A merge that conflicts with the base is a fix round, counted with the failing-checks rounds.
  // Stops the run on closed PR, no more fix rounds, or a failed live test (revert PR + hold).
  let mergeRefusal: string | null = null;
  const yoloMerge = Effect.fn(function* () {
    yield* step("yolo-ready", { returns: Schema.Void }, readyIfDraft(cfg, prRef));
    yield* sleep("yolo-settle-0", "2 minutes"); // let CI register its checks: "none" must not mean "not started"
    let fixes = 0;
    for (let k = 1; ; k++) {
      const at = yield* pullRequests.wait(`yolo-checks-${k}`, prRef, { until: "checks", timeout: "30 minutes" });
      const verdict = checksVerdict(Option.isNone(at) ? null : at.value);
      if (verdict.kind === "merged") return { pr: pr.url, outcome: "merged on GitHub", changes: 0 };
      if (verdict.kind === "closed") return yield* stop(verdict.reason);
      if (verdict.kind === "ask") return null;
      if (verdict.kind === "merge") {
        // `yolo-merge-<k>` is a try: a refused merge is data. The old `yolo-merge` step stays out of the body.
        const tried = yield* step.try(`yolo-merge-${k}`, { returns: Schema.Void }, mergeIfOpen(cfg, prRef));
        if (tried.outcome === "done") break;
        const outcome = mergeOutcome(yield* step(`yolo-merge-state-${k}`, { returns: Schema.String }, mergeStateOf(cfg, pr.url)), tried.reason);
        if (outcome === "merged") break;
        if (outcome === "other") {
          mergeRefusal = tried.reason;
          return null;
        }
        fixes++;
        if (fixes > cfg.maxReviewRounds) return yield* stop(`merge still conflicts after ${cfg.maxReviewRounds} fix rounds: ${cut(tried.reason, 300)}`);
        // 20000 + k is clear of the failing-checks rounds (10000 + k) and the human gate (k + 1)
        done = yield* cycle(ctx, thread, done.handoff, 20000 + k);
        since = (yield* step(`yolo-merge-push-${k}`, { returns: Pushed }, pushAt(branch, done.handoff))).at;
        yield* sleep(`yolo-merge-settle-${k}`, "2 minutes");
        continue;
      }
      fixes++;
      if (fixes > cfg.maxReviewRounds) return yield* stop(`checks still failing after ${cfg.maxReviewRounds} fix rounds`);
      const failing = yield* step(`yolo-checks-read-${k}`, { returns: Schema.String }, failingChecks(cfg, pr.url));
      const fixed = yield* runAgent(who, `fix-checks-${k}`, {
        thread, returns: Handoff, timeout: "2 hours",
        brief: ["The PR's CI checks failed (name, state, link):", "```", failing, "```",
          "Find the cause (open the links with `gh` if you can), fix it, commit, re-run verify, and submit the output again."].join("\n"),
      });
      // 10000 + k stays clear of the human gate's k + 1 (at most ~400 polls), so cycle step names never repeat
      done = yield* cycle(ctx, thread, fixed.value as HandoffT, 10000 + k);
      since = (yield* step(`yolo-push-${k}`, { returns: Pushed }, pushAt(branch, done.handoff))).at;
      yield* sleep(`yolo-settle-${k}`, "2 minutes");
    }
    const result = { pr: pr.url, outcome: "merged", changes: 0, commit: done.handoff.commit };
    if (postMerge.command === null) return result;

    const live = yield* step("yolo-live", { returns: Live }, liveAt(cfg, runId, postMerge));
    if (live.ok) return { ...result, outcome: "merged, live test passed" };

    const viaAct = yield* step.try("yolo-revert", { returns: Schema.Void }, pullRequests.act(prRef, "revert"));
    let revertPr: string | null = null;
    const isRequested = viaAct.outcome === "done";
    if (isRequested) {
      revertPr = yield* step("yolo-revert-find", { returns: Schema.NullOr(Schema.String) }, findRevertPr(cfg, pr.url, `${id}: ${task.title}`));
    } else {
      const viaGit = yield* step.try("yolo-revert-git", { returns: Schema.String }, revertByGit(cfg, runId, pr.url, id, task.title));
      revertPr = viaGit.outcome === "done" ? viaGit.value : null;
    }
    const reason = `live test failed after merging ${pr.url} (${postMerge.command}): ${cut(live.tail.trim().split("\n").slice(-3).join(" | "), 240)}`;
    yield* step("yolo-hold", { returns: Schema.Void }, Effect.gen(function* () {
      yield* holdEntry(task.repo).set({ since: new Date().toISOString(), reason, pr: pr.url, revertPr, runId });
    }));
    const revertNote = revertPr !== null ? `revert PR ${revertPr}`
      : isRequested ? "revert requested via GitHub; PR not found yet, check open PRs"
      : "revert PR not opened (open one by hand)";
    return yield* stop(`live test failed: ${pr.url} merged, ${revertNote}, ${task.repo} on hold (cf unhold ${task.repo})`);
  });

  if (isYolo) {
    const merged = yield* yoloMerge();
    if (merged !== null) return merged;
  }

  // The PR waits on a person, not on compute: give the run slot back, count it as in review.
  yield* step("slot-release-0", { returns: Schema.Void }, Effect.andThen(releaseSlot(task.repo, runId), markReviewing(task.repo, runId, true)));

  // Human gate: an ask, polled every 2 hours against GitHub (merged / closed / changes requested).
  let changes = 0;
  for (let k = 1; k <= 400; k++) {
    const answer = yield* ask(`human-${k}`, {
      title: `${label}: review the ${isYolo ? "PR" : "draft PR"}`, kind: "review",
      choices: [
        { value: "merge", description: "Mark ready and merge" },
        { value: "changes", description: "Send feedback back to the implementer", requireReason: true },
        { value: "close", description: "Close the PR and drop the task" },
      ],
      links: [{ label: "Pull request", url: pr.url }],
      data: { summary: done.handoff.summary, commit: done.handoff.commit, review: done.review, acceptance: done.accept,
        ...(mergeRefusal !== null ? { mergeRefused: mergeRefusal } : {}) },
      timeout: "2 hours",
    });
    let feedback: string;
    if (Option.isNone(answer)) {
      const p = yield* step(`pr-poll-${k}`, { returns: PrPoll }, pollPr(cfg, pr.url, since));
      if (p.state === "merged") return { pr: pr.url, outcome: "merged on GitHub", changes };
      if (p.state === "closed") return yield* stop("PR closed on GitHub");
      if (!p.changesRequested) continue;
      feedback = `GitHub review requested changes — ${p.changesRequested}`;
    } else if (answer.value.choice === "merge") {
      yield* step(`ready-${k}`, { returns: Schema.Void }, isV3 ? readyIfDraft(cfg, prRef) : pullRequests.act(prRef, "ready"));
      yield* step(`merge-${k}`, { returns: Schema.Void }, isV3 ? mergeIfOpen(cfg, prRef) : pullRequests.act(prRef, "merge", { mergeMethod: cfg.mergeMethod }));
      return { pr: pr.url, outcome: "merged", changes, commit: done.handoff.commit };
    } else if (answer.value.choice === "close") {
      yield* step(`close-${k}`, { returns: Schema.Void }, pullRequests.act(prRef, "close"));
      return yield* stop(`closed by reviewer: ${answer.value.reason ?? ""}`);
    } else {
      feedback = answer.value.reason ?? "";
    }
    changes++;
    if (changes > cfg.maxHumanRounds) return yield* stop(`more than ${cfg.maxHumanRounds} change rounds`);
    yield* acquire(task, runId, `h${k}`, false);
    const comments = yield* step(`feedback-${k}`, { returns: Schema.String }, prFeedback(cfg, pr.url));
    const fixed = yield* runAgent(who, `fix-human-${k}`, {
      thread, returns: Handoff, timeout: "2 hours",
      brief: ["A human reviewed the draft PR and requested changes:", "", feedback, "",
        "PR conversation and inline comments (may be empty):", "```", comments, "```",
        "Address them, commit, re-run verify, and submit the output again."].join("\n"),
    });
    done = yield* cycle(ctx, thread, fixed.value as HandoffT, k + 1);
    since = (yield* step(`push-${k}`, { returns: Pushed }, pushAt(branch, done.handoff))).at;
    yield* step(`slot-release-${k}`, { returns: Schema.Void }, releaseSlot(task.repo, runId));
  }
  return yield* stop("human gate: too many polls");
});

// Slots are always released. Worktrees: reviewer/acceptance ones always go; the implementer's only
// when the run completed (merged), so a stopped or cancelled run keeps its tree for inspection.
const cfEnd = (task: TaskT, end: { id: string; outcome: string }) =>
  Effect.gen(function* () {
    yield* runningEntry(task.repo).update(without(end.id));
    yield* reviewingEntry(task.repo).update(without(end.id));
    yield* signalAll({ channel: "cf-slot" }, null);
    for (const dir of [liveDir(end.id), `${liveDir(end.id)}-revert`]) {
      if (existsSync(dir)) yield* dropWorktree(task.config.project, dir);
    }
    // The id is not in the payload when it was allocated; find the branch by the run's tag instead.
    const me = (yield* runs({ workflow: "cf" })).find((r) => r.id === end.id);
    const id = task.id ?? me?.tags.find((t) => /^T-\d+$/.test(t));
    if (!id) return;
    const base = branchFor(id, task.title);
    const prefix = `refs/heads/${end.outcome === "completed" ? base : `${base}--`}`;
    const list = (yield* run("git", ["worktree", "list", "--porcelain"], task.config.project)).out;
    for (const block of list.split("\n\n")) {
      const path = /^worktree (.+)$/m.exec(block)?.[1];
      const ref = /^branch (.+)$/m.exec(block)?.[1];
      if (path && ref?.startsWith(prefix)) yield* run("git", ["worktree", "remove", "--force", path], task.config.project);
    }
    yield* run("git", ["worktree", "prune"], task.config.project);
    const branches = (yield* run("git", ["for-each-ref", "--format=%(refname:short)", `${prefix}*`], task.config.project)).out;
    for (const b of branches.split("\n").filter(Boolean)) yield* run("git", ["branch", "-D", b], task.config.project);
  });

const cfAsks = { spec: "Spec needs a decision", plan: "Plan needs a decision", review: "Draft PR ready for review", failure: "An agent step failed" };

// Keep versions 2 and 3 registered until `cf ls` shows no unfinished run of them (L54, L57).
workflow("cf", { version: 2, payload: Task, asks: cfAsks, onEnd: cfEnd }, cfBodyFor(2));
workflow("cf", { version: 3, payload: TaskV3, asks: cfAsks, onEnd: cfEnd }, cfBodyFor(3));
const cf = workflow("cf", { version: 4, payload: TaskV3, asks: cfAsks, onEnd: cfEnd }, cfBodyFor(4));

// ---------- cf-watch: alerts ----------
// Every 5 min: a new cf question alerts at once; open ones are reminded every `reminderEvery` inside
// `workHours` (first pass of the day = one digest); stopped and paused runs, the usage pause, a
// workflow file that failed to load, low disk and a lagging image alert once. Telegram when a token
// file is configured (read at send time, never journaled or returned); otherwise alerts only land in
// the ledger under cf/alerts/ (`t3 workflow store list cf/alerts/`). Only an accepted send is
// recorded, so a refused or failed one is retried on the next pass. Decisions: lib/policy.ts.

const QState = Schema.Struct({ runId: Schema.String, firstSentAt: Schema.String, lastSentAt: Schema.String, title: Schema.String });
const Q_PREFIX = "cf/alerts/q/";
const qEntry = (id: string) => store.entry(`${Q_PREFIX}${ledgerKey(id)}`, QState);
const ledger = (key: string) => store.entry(`cf/alerts/${key}`, Schema.String);
const HOLD_LEDGER_KEY = "hold/";
const HOLD_LEDGER = `cf/alerts/${HOLD_LEDGER_KEY}`;
const LOG_DIR = `${homedir()}/.t3/userdata/logs/`;
const STOPPED_WINDOW_MS = 24 * 3600000;
const LOAD_SCAN_OVERLAP_MS = 30 * 60000; // re-scan so a refused send is retried; the ledger dedupes

const sendTelegram = (cfg: AlertSettings, text: string) =>
  Effect.promise(async (): Promise<Attempt> => {
    if (!cfg.telegramTokenFile || !cfg.chatId) return { kind: "logged" };
    try {
      const token = readFileSync(cfg.telegramTokenFile, "utf8").trim();
      const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(20000),
        body: JSON.stringify({ chat_id: cfg.chatId, text: cut(text, TELEGRAM_LIMIT), disable_web_page_preview: true }),
      });
      const body = (await res.json().catch(() => null)) as { ok?: unknown } | null;
      return { kind: "response", status: res.status, ok: body?.ok === true };
    } catch {
      return { kind: "error" };
    }
  });

const readOr = (path: string): string => {
  try { return readFileSync(path, "utf8"); } catch { return ""; }
};

const watchOnce = Effect.gen(function* () {
  const cfg = alertSettings(JSON.parse(readFileSync(`${DIR}config/alerts.json`, "utf8")));
  const now = Date.now();
  const iso = new Date(now).toISOString();
  const lines: string[] = [];

  // Sends `text`; true when accepted (recorded), false when the next pass should retry.
  const deliver = (text: string) =>
    Effect.gen(function* () {
      const attempt = yield* sendTelegram(cfg, text);
      const accepted = deliveryOutcome(attempt) === "recorded";
      const how = accepted ? (attempt.kind === "logged" ? "logged" : "sent") : `retry (${attemptNote(attempt)})`;
      lines.push(`${how}: ${cut(text.split("\n")[0] ?? "", 160)}`);
      return accepted;
    });
  const once = (key: string, text: string) =>
    Effect.gen(function* () {
      if (Option.isSome(yield* ledger(key).get)) return;
      if (yield* deliver(text)) yield* ledger(key).set(`${iso} ${cut(text.split("\n")[0] ?? "", 200)}`);
    });

  const all = yield* runs({ workflow: "cf" });
  const byId = new Map(all.map((r) => [String(r.id), r]));
  const titleOf = (id: string) => String(byId.get(id)?.title ?? id);
  const prevPass = Option.getOrNull(yield* ledger("last-pass").get);

  // Questions
  const asked = yield* run("t3", ["workflow", "questions", "--json"], DIR, 2);
  const parsed = asked.code === 0 ? parseQuestions(asked.out) : null;
  if (parsed === null) {
    lines.push(`questions: \`t3 workflow questions\` failed (${tail(asked.out.trim(), 120)}); no question alerts this pass`);
  } else {
    const open = new Map(parsed.filter((q) => byId.has(q.runId)).map((q) => [q.id, q]));
    const reminding: Array<{ q: OpenQuestion; state: typeof QState.Type }> = [];
    for (const q of open.values()) {
      const state = yield* qEntry(q.id).get;
      if (Option.isNone(state)) {
        if (yield* deliver(formatNewQuestion(titleOf(q.runId), q))) {
          yield* qEntry(q.id).set({ runId: q.runId, firstSentAt: iso, lastSentAt: iso, title: q.title });
        }
      } else reminding.push({ q, state: state.value });
    }
    const plan = remindersFor(reminding.map((r) => ({ id: r.q.id, lastSentAt: r.state.lastSentAt })), {
      now: new Date(now), prevPass, everyMs: parseEvery(cfg.reminderEvery), workHours: cfg.workHours, timeZone: cfg.timezone,
    });
    const due = reminding.filter((r) => plan.ids.includes(r.q.id));
    if (plan.mode !== "none" && (yield* deliver(formatReminders(due.map((r) => ({ runTitle: titleOf(r.q.runId), q: r.q })), plan.mode === "digest")))) {
      for (const r of due) yield* qEntry(r.q.id).set({ ...r.state, lastSentAt: iso });
    }
    // An answered question keeps its state until its run ends: a PR-gate timeout closes human-K briefly.
    for (const e of yield* store.entries(Q_PREFIX, QState)) {
      if (!isLiveStatus(byId.get(e.value.runId)?.status)) {
        yield* store.entry(e.key, QState).delete;
      }
    }
  }

  // Stopped (last 24 h) and paused runs
  for (const r of all) {
    const id = String(r.id);
    const status = String(r.status);
    const detail = String(r.detail ?? "");
    if (status === "stopped" && isRecentlyEnded(r.endedAt, now, STOPPED_WINDOW_MS)) {
      yield* once(`run/${id}/stopped`, formatStopped(String(r.title), id, detail));
    } else if (status === "paused") {
      yield* once(`run/${id}/paused-${slugify(detail)}`, formatPaused(String(r.title), id, detail));
    }
  }

  // Usage pause
  const pause = Option.getOrNull(yield* pauseEntry.get);
  const prevPause = Option.getOrNull(yield* ledger("pause").get);
  const change = pauseTransition(prevPause, pause, now);
  const pauseNow = pauseRecord(pause, now);
  if (change === "none") { if (prevPause !== pauseNow) yield* ledger("pause").set(pauseNow); }
  else if (yield* deliver(formatPause(change, pause, prevPause))) yield* ledger("pause").set(pauseNow);

  // Repo holds (cf@3 live test failed, or `cf hold`): one alert when a hold turns on, one when it turns off
  const holds = yield* store.entries(HOLD_PREFIX, Hold);
  const recorded = yield* store.entries(HOLD_LEDGER, Schema.String);
  const heldRepos = new Set([...holds.map((e) => e.key.slice(HOLD_PREFIX.length)), ...recorded.map((e) => e.key.slice(HOLD_LEDGER.length))]);
  for (const repo of heldRepos) {
    const hold = holds.find((e) => e.key === `${HOLD_PREFIX}${repo}`)?.value ?? null;
    const prevHold = Option.getOrNull(yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).get);
    const move = holdTransition(prevHold, hold);
    const holdNow = holdRecord(hold);
    if (move === "none") { if (prevHold !== holdNow) yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).set(holdNow); }
    else if (yield* deliver(formatHold(move, repo, hold, prevHold))) yield* ledger(`${HOLD_LEDGER_KEY}${repo}`).set(holdNow);
  }

  // A workflow file that failed to load
  const since = (prevPass === null ? now : Date.parse(prevPass)) - LOAD_SCAN_OVERLAP_MS;
  const failures = parseLoadFailures(`${readOr(`${LOG_DIR}server.trace.ndjson`)}\n${readOr(`${LOG_DIR}server.trace.ndjson.1`)}`, since);
  for (const f of failures) yield* once(`load/${slugify(f.file)}/${slugify(f.reason)}`, formatLoadFailure(f));

  // Disk
  try {
    const fs = statfsSync(cfg.diskPath);
    const freeGb = (fs.bavail * fs.bsize) / 1024 ** 3;
    const prevDisk = Option.getOrNull(yield* ledger("disk").get);
    const move = diskTransition(prevDisk, freeGb, cfg.diskMinFreeGb);
    const diskNow = diskRecord(freeGb, cfg.diskMinFreeGb);
    if (move === "none") { if (prevDisk !== diskNow) yield* ledger("disk").set(diskNow); }
    else if (yield* deliver(formatDisk(move, cfg.diskPath, freeGb, cfg.diskMinFreeGb))) yield* ledger("disk").set(diskNow);
  } catch {
    lines.push(`disk: cannot read free space of ${cfg.diskPath}; skipped`);
  }

  // Image behind origin/main
  const revision = readOr(`${homedir()}/code-factory/t3/REVISION`).trim();
  const home = (yield* loadRepos).find((r) => r.repo === "code-factory")?.raw;
  if (!isSha(revision) || home === undefined) {
    lines.push("image: no REVISION or no code-factory repo config; lag check skipped");
  } else {
    const project = String(home.project);
    const base = `origin/${String(home.baseRef ?? "main")}`;
    const head = (yield* run("git", ["rev-parse", base], project)).out.trim();
    const missed = yield* run("git", ["log", "--format=%ct", `${revision}..${base}`, "--", "t3", "infra", "Makefile"], project);
    if (missed.code !== 0 || !isSha(head)) lines.push(`image: cannot compare ${revision.slice(0, 7)} with ${base}; skipped`);
    else if (isImageStale(missed.out, now, 2 * 3600000)) {
      yield* once(`image/${head}`, formatImageStale(missed.out.split("\n").filter(Boolean).length, head));
    }
  }

  yield* ledger("last-pass").set(iso);
  return lines;
});

workflow("cf-watch", { version: 1, payload: Tick, triggers: [every("5 minutes")] },
  Effect.fn(function* () {
    const sent = yield* step("watch", { returns: Schema.Array(Schema.String) }, watchOnce);
    if (sent.length === 0) return yield* skip("nothing to alert");
    return sent;
  }));

// ---------- cf-debt: debt feeder ----------
// For each repo with debt.enabled: one cf run per item file under debt.dir at origin/<base>, while
// fewer than debt.maxQueued fed runs are live, best-ranked first (Severity, Effort, filed date, path;
// debt.prefer: "effort" swaps the first two). The run key makes each item start at most once.

// eslint-disable-next-line @typescript-eslint/no-unused-vars -- the schema exists only to define the type below
const DebtCfg = Schema.Struct({
  enabled: Schema.Boolean, dir: Schema.String, maxQueued: Schema.Number,
  prefer: Schema.optional(Schema.Literals(["severity", "effort"])),
});

const debtOnce = Effect.gen(function* () {
  const started: string[] = [];
  const live = yield* liveCfRuns;
  const all = yield* runs({ workflow: "cf" });
  for (const { repo, raw } of yield* loadRepos) {
    const debt = raw.debt as typeof DebtCfg.Type | undefined;
    if (!debt?.enabled) continue;
    const { debt: _d, ...config } = raw;
    const cfgv = config as unknown as Cfg;
    yield* run("git", ["fetch", "origin", cfgv.baseRef], cfgv.project);
    const files = (yield* run("git", ["ls-tree", "-r", "--name-only", `origin/${cfgv.baseRef}`, "--", debt.dir], cfgv.project)).out
      .split("\n").filter((f) => f.endsWith(".md")).sort();
    const keyOf = (f: string) => `cf/${repo}/debt/${f}/`;
    const queued = all.filter((r) => live.has(r.id) && r.key?.startsWith(`cf/${repo}/debt/`)).length;
    const startedKeys = new Set(all.map((r) => r.key ?? ""));
    const texts = new Map<string, string>();
    for (const f of files.filter((f) => !startedKeys.has(keyOf(f)))) {
      const shown = yield* run("git", ["show", `origin/${cfgv.baseRef}:${f}`], cfgv.project);
      if (shown.code === 0) texts.set(f, shown.out);
      else yield* Effect.logWarning(`debt item skipped: ${f}: ${tail(shown.out, 200)}`);
    }
    for (const f of debtToStart(files, texts, startedKeys, keyOf, queued, debt.maxQueued, debt.prefer)) {
      const key = keyOf(f);
      const body = texts.get(f) ?? "";
      // `cf` is the version-4 definition: fed runs start on v4.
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
