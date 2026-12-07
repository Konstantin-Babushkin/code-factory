// Pure core policy for cf.ts: the pipeline and YOLO decisions and what several modules share. No T3 globals, no I/O,
// so `node --test` covers it (t3/tests/). The decision groups with their own module: watch.ts (alerts), budget.ts
// (USD spend limits), debt.ts (debt ranking), livecheck.ts (registration and log decisions).
// cf.ts imports this file dynamically with its mtime in the URL, so the T3 module cache is bypassed:
// `make t3.deploy` hot-reloads a change here. It also stamps the deployed cf.ts with a hash of lib/,
// because the loader re-evaluates a workflow file only when its bytes change.

export const tail = (s: string, n = 4000): string => (s.length > n ? `…${s.slice(-n)}` : s);

// The live test's output as the step returns it: at most 4000 characters, the end of the output.
export const LIVE_TAIL_LIMIT = 4000;
export const liveTail = (out: string): string =>
  out.length > LIVE_TAIL_LIMIT ? `…${out.slice(-(LIVE_TAIL_LIMIT - 1))}` : out;

export const slugify = (s: string): string =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

export const branchFor = (id: string, title: string): string => `cf/${id}-${slugify(title)}`;

export type ModelRef = { readonly instanceId: string; readonly model: string };
export const isSameModel = (a: ModelRef, b: ModelRef): boolean =>
  a.instanceId === b.instanceId && a.model === b.model;

export const fill = (tpl: string, vars: Readonly<Record<string, string>>): string =>
  tpl.replace(/\{\{(\w+)\}\}/g, (m: string, k: string) => (k in vars ? vars[k] : m));

export const bullets = (xs: ReadonlyArray<string>): string =>
  xs.length ? xs.map((x) => `- ${x}`).join("\n") : "- (none)";

// ASSUMPTION: a provider usage/rate limit surfaces in a failed agent's reason with one of these.
const LIMIT = /usage limit|rate[ -]?limit|\b429\b|overloaded|quota|too many requests/i;
export const isUsageLimit = (reason: string): boolean => LIMIT.test(reason);

export type GateMode = "human" | "auto" | "none";
// YOLO (L54) turns a human gate into an auto gate: it still asks on questions or high ambiguity.
export const effectiveGateMode = (mode: GateMode, isYolo: boolean): GateMode =>
  isYolo && mode === "human" ? "auto" : mode;

export type PostMerge = { readonly command: string | null; readonly timeoutMinutes: number };
export type YoloSettings = { readonly isYolo: boolean; readonly postMerge: PostMerge };
const DEFAULT_POST_MERGE_MINUTES = 30;
// `yolo` and `postMerge` of a repo config; a missing or mistyped field takes its default, so the
// configs written before cf@3 keep working. Only `yolo: true` turns YOLO on.
export const yoloSettings = (raw: unknown): YoloSettings => {
  const o = asRecord(raw);
  const pm = asRecord(o.postMerge);
  const minutes = pm.timeoutMinutes;
  return {
    isYolo: o.yolo === true,
    postMerge: {
      command: str(pm.command),
      timeoutMinutes: typeof minutes === "number" && Number.isFinite(minutes) && minutes > 0 ? minutes : DEFAULT_POST_MERGE_MINUTES,
    },
  };
};

export type Standing = { readonly state: string; readonly checks: string };
export type ChecksVerdict =
  | { readonly kind: "merge" | "fix" | "ask" | "merged" }
  | { readonly kind: "closed"; readonly reason: string };
// What a YOLO run does once `pullRequests.wait` returned `standing` (null = the wait timed out).
// Merged or closed ends the wait whatever the checks say, so the state is read first.
export const checksVerdict = (standing: Standing | null): ChecksVerdict => {
  if (standing === null) return { kind: "ask" };
  const state = standing.state.toLowerCase();
  if (state === "merged") return { kind: "merged" };
  if (state !== "open") return { kind: "closed", reason: `PR ${state || "state unknown"} on GitHub` };
  if (standing.checks === "passing" || standing.checks === "none") return { kind: "merge" };
  return { kind: standing.checks === "failing" ? "fix" : "ask" };
};

export type MergeOutcome = "merged" | "conflict" | "other";
export type MergeView = { readonly state: string; readonly mergeability: string; readonly mergeStatus: string };
// What a refused YOLO merge means, from the PR as GitHub shows it after the refusal (lowercase words, as the GitHub
// port reports them). conflict (the PR conflicts with the base, or the base moved): rebase in a fix round.
// GitHub computes mergeability lazily: a read still unknown after re-reading counts as a conflict when the
// refusal text says "merge conflicts". other (blocked, unknown, closed, unreadable): a person decides.
export const mergeOutcomeOf = (view: MergeView, refusal: string): MergeOutcome => {
  if (view.state === "merged") return "merged";
  if (view.state !== "open") return "other";
  if (view.mergeability === "conflicting") return "conflict";
  if (view.mergeability === "unknown" && /merge conflicts/i.test(refusal)) return "conflict";
  return ["dirty", "behind"].includes(view.mergeStatus) ? "conflict" : "other";
};

// What `yolo-merge-<k>` journals for a refused merge: the GitHub port's verdict, as one word.
export const mergeVerdictText = (refusal: { readonly kind: string }): MergeOutcome =>
  refusal.kind === "merged" ? "merged" : refusal.kind === "conflict" ? "conflict" : "other";

export type PrFailure = { readonly kind: "not-found" } | { readonly kind: "failed"; readonly reason: string };
export const prFailureText = (failure: PrFailure): string => (failure.kind === "failed" ? failure.reason : "pull request not found");

export type PrCheck = { readonly name: string; readonly state: string; readonly link: string };
// Names and links of the checks that are not green, for the implementer's fix brief.
export const failingChecksText = (checks: ReadonlyArray<PrCheck>): string => {
  const notGreen = checks.filter((c) => c.state === "failing" || c.state === "pending");
  return notGreen.length === 0 ? "(no check is failing or pending now)" : bullets(notGreen.map((c) => `${c.name} (${c.state}) ${c.link}`));
};

export type PrComment = { readonly author: string; readonly body: string; readonly path: string | null; readonly line: number | null };
const FEEDBACK_LIMIT = 6000;
// The PR conversation and the inline review comments, for the implementer's fix brief.
export const feedbackText = (comments: ReadonlyArray<PrComment>): string => {
  const talk = comments.filter((c) => c.path === null).map((c) => `${c.author}: ${c.body}`);
  const inline = comments.filter((c) => c.path !== null).map((c) => `${c.path}:${c.line ?? "?"} ${c.author}: ${c.body}`);
  return tail(`${talk.join("\n")}\n--- inline ---\n${inline.join("\n")}`, FEEDBACK_LIMIT);
};

// `sh` arguments for a configured command. A login shell sources /etc/profile, which resets PATH and
// drops the server's own entries (where `t3` lives): the server PATH is put back in front of the command.
export const shellArgs = (command: string, serverPath: string | undefined): ReadonlyArray<string> => {
  if (!serverPath) return ["-lc", command];
  const quoted = `'${serverPath.replaceAll("'", `'\\''`)}'`;
  return ["-lc", `PATH=${quoted}:"$PATH"; export PATH; ${command}`];
};

// The pidfile of a configured command (ports/shell.ts): the process-group id of the command that runs in a directory,
// so a re-run of the step (hot reload, engine interrupt) can end the group the interrupted attempt left behind.
// In a git work tree it sits in the repository's own git directory (never in `git status`), in `cf-shell-pids/` named by the
// working directory. For a linked worktree that is the main repository's git directory, not the worktree's admin
// directory: the post-merge and red-check callers remove their worktree and add it again before they run, and
// `git worktree remove` / `prune` delete the admin directory but not its parent. A directory that is no work tree gets
// a hidden file in itself.
export const SHELL_PIDFILE_DIR = "cf-shell-pids";
export type DotGit = { readonly kind: "none" } | { readonly kind: "dir" } | { readonly kind: "file"; readonly text: string };

export const pidfilePath = (cwd: string, dotGit: DotGit): string => {
  const root = cwd.replace(/\/+$/, "");
  const inCwd = `${root}/.cf-shell.pid`;
  const inGitDir = (gitDir: string): string => `${gitDir}/${SHELL_PIDFILE_DIR}/${encodeURIComponent(cwd)}.pid`;
  if (dotGit.kind === "none") return inCwd;
  if (dotGit.kind === "dir") return inGitDir(`${root}/.git`);
  const named = /^gitdir:[ \t]*(\S.*?)\s*$/m.exec(dotGit.text)?.[1]?.replace(/\/+$/, "");
  if (!named) return inCwd;
  const gitDir = named.startsWith("/") ? named : `${root}/${named}`;
  return inGitDir(gitDir.replace(/\/worktrees\/[^/]+$/, ""));
};

export const parseGroupId = (text: string): number | null => {
  const trimmed = text.trim();
  if (!/^[1-9]\d*$/.test(trimmed)) return null;
  const id = Number(trimmed);
  return Number.isSafeInteger(id) ? id : null;
};

// The process group in a /proc/<pid>/stat line: the field after the state and the parent, past the `(name)` that may hold spaces.
export const groupOfStat = (stat: string): number | null => {
  const fields = stat.slice(stat.lastIndexOf(")") + 1).trim().split(/\s+/);
  return parseGroupId(fields[2] ?? "");
};

export type LeftoverFacts = {
  readonly isAlive: boolean;
  // The group of the process whose id is the pgid; null when it is gone or /proc is unreadable.
  readonly leaderGroup: number | null;
  // Groups never killed: the server's own process, its parent and its group.
  readonly ownGroups: ReadonlyArray<number | null>;
};
// A recycled pid that now leads nothing (or another group) must not be killed.
export const shouldKillGroup = (pgid: number | null, facts: LeftoverFacts): pgid is number =>
  pgid !== null && facts.isAlive && !facts.ownGroups.includes(pgid) && (facts.leaderGroup === null || facts.leaderGroup === pgid);

// What a configured command left (ports/shell.ts): one of three results, never an exit code next to raw output.
export type CommandRun =
  | { readonly ok: true; readonly tail: string }
  | { readonly failed: true; readonly exitCode: number; readonly tail: string }
  | { readonly timedOut: true; readonly tail: string };
// A finished process before it is a CommandRun; `exitCode` is null when a signal ended it.
export type RawRun = { readonly exitCode: number | null; readonly isTimedOut: boolean; readonly output: string };

export const settleRun = (raw: RawRun, cut: (output: string) => string): CommandRun => {
  const tail = cut(raw.output);
  if (raw.isTimedOut) return { timedOut: true, tail };
  if (raw.exitCode === 0) return { ok: true, tail };
  return { failed: true, exitCode: raw.exitCode ?? 1, tail };
};

// The `Check` fields of a step that ran a configured command: `<label> passed`, `<label> exit <code>`, `<label> timed out`.
export const describeRun = (label: string, run: CommandRun): { readonly ok: boolean; readonly reason: string; readonly tail: string } => {
  if ("ok" in run) return { ok: true, reason: `${label} passed`, tail: run.tail };
  if ("failed" in run) return { ok: false, reason: `${label} exit ${run.exitCode}`, tail: run.tail };
  return { ok: false, reason: `${label} timed out`, tail: run.tail };
};

export type Hold = {
  readonly since: string;
  readonly reason: string;
  readonly pr: string | null;
  readonly revertPr: string | null;
  readonly runId: string | null;
};
export const isHeld = (hold: Hold | null): boolean => hold !== null;

// What cf/alerts/hold/<repo> records: "on:<since>" while that hold is set, else "off".
export const holdRecord = (hold: Hold | null): string => (hold === null ? "off" : `on:${hold.since}`);
export const holdTransition = (prevRecorded: string | null, hold: Hold | null): "on" | "off" | "none" => {
  if (hold !== null) return prevRecorded === holdRecord(hold) ? "none" : "on";
  return prevRecorded?.startsWith("on:") ? "off" : "none";
};

// The fresh worktree of origin/<base> that the post-merge command runs in: one per run.
export const liveDirName = (runId: string): string => `cf-live-${runId.replace(/[^A-Za-z0-9]/g, "").slice(-24)}`;

// Whether a run's temporary directory may be removed: only a direct child of `tempDir` with a name. A mutated or
// buggy directory name (`""` makes `<tempDir>/`) must never turn the recursive removal into a wipe of `tempDir`.
export type RunDirRemoval = { readonly ok: true } | { readonly ok: false; readonly reason: string };
export const runDirRemoval = (tempDir: string, dir: string): RunDirRemoval => {
  const refuse = (why: string): RunDirRemoval => ({ ok: false, reason: `${dir} ${why} (temp dir ${tempDir})` });
  const base = tempDir.replace(/\/+$/, "");
  if (base === "") return refuse("is not under a named temp dir");
  if (dir.split("/").includes("..")) return refuse("has a `..` segment");
  if (!dir.startsWith(`${base}/`)) return refuse("is not inside the temp dir");
  const name = dir.slice(base.length + 1);
  if (name === "" || name === ".") return refuse("has no directory name");
  if (name.includes("/")) return refuse("is not a direct child of the temp dir");
  return { ok: true };
};

// The fresh worktree of the merged base tip that the post-merge live check runs the product from: one per run, under CF_LIVE_ROOT
// (the directory the host Docker daemon sees at the same path). Not `liveDirName`: that one lives in the temp dir.
export const postDirName = (runId: string): string => `cf-post-${runId.replace(/[^A-Za-z0-9]/g, "").slice(-24)}`;

export type PrListItem = { readonly url: string; readonly title: string; readonly body: string };
// The open revert PR of PR `number` (GitHub titles it `Revert "<title>"` and says `Reverts <repo>#<n>`).
export const pickRevertPr = (items: ReadonlyArray<PrListItem>, number: string, prTitle: string): string | null => {
  if (!/^\d+$/.test(number)) return null;
  const byBody = new RegExp(`\\bReverts\\s+\\S*#${number}\\b`);
  const hit = items.find((x) => x.url !== "" && byBody.test(x.body))
    ?? items.find((x) => x.url !== "" && x.title.startsWith("Revert") && x.title.includes(prTitle));
  return hit?.url ?? null;
};

// "pass" goes on without a person; "ask" puts the stage's output to one.
export const gateDecision = (
  mode: GateMode, ambiguity: number, questions: ReadonlyArray<string>, maxAmbiguity: number,
): "pass" | "ask" => {
  if (mode === "none") return "pass";
  if (mode === "human") return "ask";
  return ambiguity <= maxAmbiguity && questions.length === 0 ? "pass" : "ask";
};

export const isReviewCapReached = (
  reviewing: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string, cap: number,
): boolean => reviewing.filter((x) => live.has(x) && x !== runId).length >= cap;

// Slots (L85): `running` holds the runs with a slot, `queue` the runs waiting for one in request order, `starters` the queued runs
// that wait at their start slot (the review cap holds those, no other). Each step below is one atomic store update in the pipeline,
// computed from the value it is handed; ended runs (not in `live`) drop out. A run joins the queue once, at the tail.
const isKept = (live: ReadonlySet<string>, runId: string) => (x: string): boolean => live.has(x) || x === runId;
export const joinSlotQueue = (queue: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string): ReadonlyArray<string> => {
  const kept = queue.filter((x, i, all) => isKept(live, runId)(x) && all.indexOf(x) === i);
  return kept.includes(runId) ? kept : [...kept, runId];
};

// The run takes a slot only as the head, with room. The head is the first queued live run the review cap does not hold: a start
// waiter that the cap refuses keeps its place but lets the runs behind it pass (a review's own fix round needs a slot to finish).
// The cap is judged per candidate, the same for every asker: a fix round that is itself in `reviewing` counts toward the cap
// that holds a start waiter, so the two never each wait for the other.
export type SlotRequest = {
  readonly queue: ReadonlyArray<string>; readonly starters: ReadonlyArray<string>; readonly live: ReadonlySet<string>;
  readonly runId: string; readonly maxRunning: number; readonly reviewing: ReadonlyArray<string>; readonly wipReviewCap: number;
};
export const slotHolders = (running: ReadonlyArray<string>, req: SlotRequest): ReadonlyArray<string> => {
  const kept = running.filter(isKept(req.live, req.runId));
  if (kept.includes(req.runId)) return kept;
  const head = req.queue.filter(isKept(req.live, req.runId)).find((x) => !(req.starters.includes(x) && isReviewCapReached(req.reviewing, req.live, x, req.wipReviewCap)));
  return head === req.runId && kept.length < req.maxRunning ? [...kept, req.runId] : kept;
};

// cf@9 (L75): an ask that waits on a person frees the run's running slot unless the repo keeps it (`holdSlotWhenBlocked`).
// cf@8 never frees it here, whatever the flag says. The review gate has its own rule (it also counts as reviewing).
// cf@11 (L84): a run frees a slot only if it holds one (`isSlotHeld`): a step that fails before the start slot or while the run
// waits at the review gate asks a person too, and a retry there must not take a slot the run never had. cf@9 and cf@10 ignore `isSlotHeld`.
export type BlockedAsk = "spec" | "plan" | "failure";
export const FIRST_VERSION_FREEING_SLOT_AT_ASK = 9;
export const FIRST_VERSION_ASKING_AT_STEP_FAILURE = 11;
const SLOT_FREEING_ASKS: ReadonlySet<BlockedAsk> = new Set<BlockedAsk>(["spec", "plan", "failure"]);
export const releasesSlotAtAsk = (
  args: { readonly version: number; readonly holdSlotWhenBlocked: boolean; readonly ask: BlockedAsk; readonly isSlotHeld: boolean },
): boolean =>
  args.version >= FIRST_VERSION_FREEING_SLOT_AT_ASK && !args.holdSlotWhenBlocked && SLOT_FREEING_ASKS.has(args.ask)
  && (args.version < FIRST_VERSION_ASKING_AT_STEP_FAILURE || args.isSlotHeld);

// cf@11 (L84): a step with external I/O that throws is data, not an engine pause (a paused run keeps its slot, and counts as live
// for ever). `idempotent` steps retry inside the step first, `once` steps never run twice by themselves, `plain` steps are store
// or clock work, or handle their own failure, and stay as they were.
export const asksAtStepFailure = (version: number): boolean => version >= FIRST_VERSION_ASKING_AT_STEP_FAILURE;
export type StepClass = "idempotent" | "once" | "plain";
// Bounded: `times` more tries after the first, the wait before try n is `seconds` * 2^(n-1): 30 s, 60 s, 120 s. A longer outage reaches the ask.
export const STEP_RETRY = { times: 3, seconds: 30 } as const;
export type StepRetry = { readonly times: number; readonly seconds: number };
export const stepRetryOf = (cls: StepClass): StepRetry | null => (cls === "idempotent" ? STEP_RETRY : null);
// Which class a step is, by its journal name (cf@11 body; a name ends in `#<n>` on the n-th try after an ask). First match wins.
const STEP_CLASSES: ReadonlyArray<readonly [RegExp, StepClass]> = [
  [/^(id|pushed-at-0)$/, "plain"],
  [/\/(pause-check-\d+|limit)$/, "plain"],
  [/^(slot|hold-check|rt-lock)-/, "plain"],
  [/-hold$/, "plain"],
  [/^walkthrough-/, "plain"],
  // These already turn their own failure into a value (`attempt` or `stepTry` inside the GitHub port).
  [/^yolo-merge-\d+$|-revert$/, "plain"],
  [/^(yolo-ready|ready-\d+|merge-\d+|close-\d+|rt-start-.+|pm-start|pm-command|yolo-live)$/, "once"],
  [/\/budget\?$/, "idempotent"],
  [/^(prompts|rt-orphans|publish-pr|pm-base|pm-plan|pm-stop|pm-drop)$/, "idempotent"],
  [/^(rebase|verify|e2e|red-check|rt-plan|rt-stop|yolo-checks-read|yolo-merge-push|yolo-push|push|feedback|pr-poll)-/, "idempotent"],
  [/-revert-find$/, "idempotent"],
];
// null: not in the table. The body treats it like `once` (the safe side); step-failure.test.ts fails on it, so none goes unseen.
export const stepClassOf = (name: string): StepClass | null => {
  const base = name.replace(/#\d+$/, "");
  return STEP_CLASSES.find(([re]) => re.test(base))?.[1] ?? null;
};

// cf@10 (L83): a run that reaches the human review gate gets a walkthrough page (the pr-walkthrough skill, L77) before the ask
// and again after each change round that pushed a new head. A page is orientation for a person, so a run that never reaches the
// gate (a YOLO merge) gets none, and every run that does reach it gets one, YOLO or not.
export const FIRST_VERSION_WITH_WALKTHROUGH = 10;
// The agent writes the page data, `render.py` validates it; a failed render goes back to the agent once.
export const WALKTHROUGH_MAX_ATTEMPTS = 2;
export const hasWalkthrough = (version: number): boolean => version >= FIRST_VERSION_WITH_WALKTHROUGH;

export type WalkthroughFacts = {
  readonly prNumber: number | null;
  // null: git could not tell.
  readonly isIgnored: boolean | null;
};
export type WalkthroughDecision =
  | { readonly kind: "build"; readonly prNumber: number }
  | { readonly kind: "skip"; readonly reason: string };
export const walkthroughDecision = (facts: WalkthroughFacts): WalkthroughDecision => {
  if (facts.prNumber === null) return { kind: "skip", reason: "the PR url has no number" };
  if (facts.isIgnored === null) return { kind: "skip", reason: "git could not tell whether /.pr-walkthroughs/ is gitignored" };
  if (!facts.isIgnored) return { kind: "skip", reason: "the repo does not gitignore /.pr-walkthroughs/" };
  return { kind: "build", prNumber: facts.prNumber };
};

// The role that writes the page data: the repo config's `walkthrough` model, else the implementer's.
export const walkthroughModel = (cfg: { readonly implementer: ModelRef; readonly walkthrough?: ModelRef }): ModelRef => cfg.walkthrough ?? cfg.implementer;

const PR_NUMBER = /\/pull\/(\d+)(?:[/?#].*)?$/;
export const prNumberOf = (url: string): number | null => {
  const m = PR_NUMBER.exec(url);
  return m === null ? null : Number(m[1]);
};

// The page is served at /<repo dir>/<n>.html (L80) on a host port the container learns from CF_WALKTHROUGH_PORT; without a usable
// port the link is the path alone.
export const walkthroughPageUrl = (project: string, prNumber: number, port: string | null): string => {
  const repoDir = project.replace(/\/+$/, "").split("/").pop() ?? "";
  const path = `/${repoDir}/${prNumber}.html`;
  const n = port === null ? NaN : Number(port);
  return Number.isInteger(n) && n >= 1 && n <= 65535 ? `http://localhost:${n}${path}` : path;
};
// A cf verify record is proof for a PR head only when it passed at that very commit (short and full shas of one commit match).
// The brief of the page's agent gets it as `verifyHead`, `verifyResult`, `verifyTail`; no proof says so, so the agent cannot take it for one.
export type VerifyRecord = { readonly ok: boolean; readonly reason: string; readonly head: string; readonly tail: string };
export const VERIFY_PROOF_TAIL_CHARS = 1500;
const MIN_SHA_CHARS = 7;
const isSameCommit = (a: string, b: string): boolean => {
  const [x, y] = [a.trim().toLowerCase(), b.trim().toLowerCase()];
  return Math.min(x.length, y.length) >= MIN_SHA_CHARS && (x.startsWith(y) || y.startsWith(x));
};
export const isVerifyProofFor = (prHead: string | null, record: VerifyRecord | null): boolean =>
  prHead !== null && record !== null && record.ok && isSameCommit(prHead, record.head);
export const verifyProofVars = (prHead: string | null, record: VerifyRecord | null): Readonly<Record<"verifyHead" | "verifyResult" | "verifyTail", string>> => {
  if (record === null) return { verifyHead: "-", verifyResult: "none: this run has no verify record; not proof", verifyTail: "" };
  if (!isVerifyProofFor(prHead, record)) {
    const why = record.ok ? `passed at ${record.head}, not at the PR head` : `failed: ${cut(record.reason, 200)}`;
    return { verifyHead: record.head, verifyResult: `${why}; not proof`, verifyTail: "" };
  }
  return { verifyHead: record.head, verifyResult: `passed at the PR head: ${cut(record.reason, 200)}`, verifyTail: tail(record.tail.trim(), VERIFY_PROOF_TAIL_CHARS) };
};
// The PR's head, read in the step `walkthrough-check-<k>` (the worktree's HEAD, which is what the branch was pushed at). The step's journaled
// value has no field for it (cf@10 and cf@11 steps keep their types), so a plan that builds carries it in `reason`, which is otherwise empty
// then. A journal from before this has an empty reason: no head, so no proof.
const HEAD_NOTE = "head ";
export const walkthroughHeadNote = (head: string | null): string => (head === null || head === "" ? "" : `${HEAD_NOTE}${head}`);
export const walkthroughHeadOf = (note: string): string | null => (note.startsWith(HEAD_NOTE) && note.length > HEAD_NOTE.length ? note.slice(HEAD_NOTE.length) : null);
export const walkthroughSkipLine = (task: string, prNumber: number | null, reason: string): string =>
  `walkthrough: ${task} PR #${prNumber ?? "?"}: skipped: ${cut(reason.replace(/\s+/g, " ").trim(), 300)}`;

export const withoutId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  xs.filter((x) => x !== id);

export const withId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  [...withoutId(xs, id), id];

// Allocated task ids start at T-0102 (T-0101 was the first cf@1 task).
export const FIRST_ID_COUNTER = 102;
export const taskId = (n: number): string => `T-${String(n).padStart(4, "0")}`;

export type PrReview = {
  readonly state: string;
  readonly submittedAt: string;
  readonly body: string;
  readonly author: string;
};
// The newest "changes requested" review submitted after `since` (ISO time), as fix feedback.
export const changesRequestedSince = (reviews: ReadonlyArray<PrReview>, since: string): string | null => {
  const hit = reviews.filter((r) => r.state === "changes-requested" && r.submittedAt > since).pop();
  return hit ? `${hit.author || "reviewer"}: ${hit.body || "(no summary; see inline comments)"}` : null;
};

// ---------- shared by the cf body and cf-watch (the alert decisions are in watch.ts) ----------

// A run that has not ended; liveCfRuns and cf-watch's question-state prune use the same set.
export const isLiveStatus = (status: unknown): boolean => ["running", "waiting", "paused"].includes(String(status));

// ---------- ending the agent threads of a run (L76) ----------

// A step of a run as `t3 workflow show` lists it: `threadId` is set on an agent step that has started a thread.
export type JournalStep = { readonly kind: string; readonly threadId: string | null };
// null: T3 does not say (the thread is gone, or the read failed).
export type ThreadStanding = { readonly threadId: string; readonly status: string | null };

// The threads of the run's own agent steps, each once, in step order.
export const agentThreadIds = (steps: ReadonlyArray<JournalStep>): ReadonlyArray<string> => {
  const ids = steps.flatMap((s) => (s.kind === "agent" && s.threadId !== null ? [s.threadId] : []));
  return [...new Set(ids)];
};

// T3 0.1.12 thread states: `running` is in a turn, `waiting` is a turn held open by a background task (it starts a new turn
// when the task exits); `completed`, `failed` and `interrupted` threads are idle. `starting`, `queued` and `preparing` are
// the in-flight states T3 0.1.9 named (v1 runner), ended too.
const WORKING_THREAD_STATUSES = ["running", "waiting", "starting", "queued", "preparing"];
export const isThreadWorking = (status: string | null): boolean => status !== null && WORKING_THREAD_STATUSES.includes(status);

export const threadsToEnd = (standings: ReadonlyArray<ThreadStanding>): ReadonlyArray<string> =>
  standings.filter((t) => isThreadWorking(t.status)).map((t) => t.threadId);

export const cut = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export const isSha = (s: string | null): s is string => s !== null && /^[0-9a-f]{40}$/.test(s);

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

export type Pause = { readonly until: string; readonly reason: string } | null;

// Whole minutes left of the pause, rounded up; 0 with no entry or an expired one.
export const pauseRemainingMinutes = (pause: Pause, now: number): number =>
  pause === null ? 0 : Math.max(0, Math.ceil((Date.parse(pause.until) - now) / 60000));

// cf@4 and later wait on the cf-pause channel at most this long before it re-reads the pause, so a pause that
// was extended or shortened is noticed even when no signal comes (L57).
export const PAUSE_RECHECK_MINUTES = 10;
export const pauseWaitMinutes = (remaining: number): number => Math.min(remaining, PAUSE_RECHECK_MINUTES);

// ---------- red-first check (cf-ports task 3b): a fix must come with a test that fails on the base ----------

// What the spec says the task is: `fix` repairs a bug. A spec of an older journal has no `kind`: it is a `change`.
export type SpecKind = "fix" | "change";

// How one test file behaved on the base's code (the branch's test file in a worktree of origin/<base>).
// unrunnable: no command is known for the file, so nothing was run.
// missing-dependency: the file imports an npm package the base worktree cannot resolve; says nothing about the bug.
export type BaseOutcome = "fails" | "passes" | "errors" | "unrunnable" | "missing-dependency";
export type RedCheckFile = { readonly path: string; readonly isNew: boolean; readonly outcome: BaseOutcome };
export type RedVerdict = "pass" | "send-back";

const TEST_FILE = /(^|\/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$/;
export const isTestFile = (path: string): boolean => TEST_FILE.test(path);

const NODE_TEST_FILE = /\.test\.[cm]?[jt]s$/;
const PYTHON_TEST_FILE = /(^|\/)test_[^/]*\.py$|_test\.py$/;
const shellQuote = (s: string): string => `'${s.replaceAll("'", `'\\''`)}'`;

// The command that runs one test file: the repo's `testCommand` (`{{file}}` is the quoted path) when it has
// one, else the runner of this repo's own test kinds. null: no command is known for the file.
export const testRunCommand = (path: string, configured: string | null): string | null => {
  const file = shellQuote(path);
  if (configured !== null && configured.trim() !== "") return fill(configured, { file });
  if (NODE_TEST_FILE.test(path)) return `node --test ${file}`;
  if (PYTHON_TEST_FILE.test(path)) return `uv run pytest ${file}`;
  return null;
};

// A non-zero exit that is not a failed test: the file did not load or the runner is missing. A failing
// assertion and a missing import both exit 1, so the output tells them apart.
const LOAD_ERROR = /ERR_MODULE_NOT_FOUND|Cannot find (module|package)|does not provide an export named|ModuleNotFoundError|ImportError|SyntaxError|ERROR collecting|no tests ran|command not found/i;
// Node names a missing npm package `Cannot find package 'fast-check'`; a missing repo file is `Cannot find module '/path'`.
const MISSING_BARE_PACKAGE = /Cannot find package '[^'./][^']*'/;
const RUNNER_MISSING_EXIT_CODES: ReadonlyArray<number> = [126, 127];

export const classifyBaseRun = (run: CommandRun): Exclude<BaseOutcome, "unrunnable"> => {
  if ("ok" in run) return "passes";
  if ("timedOut" in run) return "errors";
  if (RUNNER_MISSING_EXIT_CODES.includes(run.exitCode)) return "errors";
  if (MISSING_BARE_PACKAGE.test(run.tail)) return "missing-dependency";
  return LOAD_ERROR.test(run.tail) ? "errors" : "fails";
};

// A fix needs a test file that fails on the base. An error on the base counts as a failure only for a NEW file:
// a new test of the fix's own module or function cannot load on a base that lacks it, which is red for the
// right reason. A changed test file that errors on the base broke for another reason (a helper, a moved file),
// so it proves nothing. A missing npm package is never red: it is the worktree's setup, not the bug. A `change`
// is never sent back; the results are still logged.
export const redCheckVerdict = (kind: SpecKind | undefined, results: ReadonlyArray<RedCheckFile>): RedVerdict => {
  if (kind !== "fix") return "pass";
  const isRed = (r: RedCheckFile): boolean => r.outcome === "fails" || (r.outcome === "errors" && r.isNew);
  return results.some(isRed) ? "pass" : "send-back";
};

export const redCheckNote = (baseRef: string, results: ReadonlyArray<RedCheckFile>): string => {
  const describe = (r: RedCheckFile): string =>
    r.outcome === "missing-dependency" ? "an npm package it imports is missing on the base, so this is not red" : r.outcome;
  const lines = results.map((r) => `${r.path} (${r.isNew ? "new" : "changed"}): ${describe(r)} on origin/${baseRef}`);
  return lines.length === 0 ? "No test file was added or changed on the branch." : lines.join("\n");
};

export const NO_RED_TEST_REASON = "no test reproduces the bug";

// The directory of the temporary worktree of origin/<base> the red check runs in: one per run.
export const redDirName = (runId: string): string => `cf-red-${runId.replace(/[^A-Za-z0-9]/g, "").slice(-24)}`;

// --- Product runtime (L61 task 2): decisions about the product's own Compose stack on the host daemon ---
// The port (lib/ports/runtime.ts) turns `docker compose config` into this model and asks these functions what it means.

export type RuntimePhase = "pre" | "post";

export const PROJECT_NAME_MAX = 63;
// The longest a start or a stop of the product's stack may be given (config bound and the port's own).
export const RUNTIME_MAX_MINUTES = 120;
const MIN_RUN_TAIL = 8;
const PROJECT_PREFIX = "cf-";
const LONGEST_PHASE_SEGMENT = "-post-";
// Room is kept for MIN_RUN_TAIL characters of the run id after the longest `cf-<instance>-post-`.
export const MAX_INSTANCE_LENGTH = PROJECT_NAME_MAX - PROJECT_PREFIX.length - LONGEST_PHASE_SEGMENT.length - MIN_RUN_TAIL;
const INSTANCE_NAME = /^[a-z0-9][a-z0-9_-]*$/;
// The run tail has no `-` or `_`: the last two `-` separated parts of an owned name are always phase and tail, so no
// name can belong to two instances (`a` and `a-pre` would otherwise both own `cf-a-pre-pre-x`).
const OWNED_SUFFIX = /^(pre|post)-[a-z0-9]+$/;

export const isValidInstance = (instance: string): boolean => INSTANCE_NAME.test(instance) && instance.length <= MAX_INSTANCE_LENGTH;

// null: the instance cannot own names, or the run id has no letter or digit to tell runs apart.
export const runtimeProjectName = (instance: string, phase: RuntimePhase, runId: string): string | null => {
  if (!isValidInstance(instance)) return null;
  const prefix = `${PROJECT_PREFIX}${instance}-${phase}-`;
  const tail = runId.toLowerCase().replace(/[^a-z0-9]/g, "").slice(-(PROJECT_NAME_MAX - prefix.length));
  return tail === "" ? null : `${prefix}${tail}`;
};

// The only test between a bug and somebody else's containers: stop and connect act on a project only when this is true.
export const isOwnedProject = (instance: string, name: string): boolean => {
  if (!isValidInstance(instance) || name.length > PROJECT_NAME_MAX) return false;
  const prefix = `${PROJECT_PREFIX}${instance}-`;
  return name.startsWith(prefix) && OWNED_SUFFIX.test(name.slice(prefix.length));
};

export const ownedProjects = (instance: string, names: ReadonlyArray<string>): ReadonlyArray<string> =>
  names.filter((name) => isOwnedProject(instance, name));

// Owned projects no live run can name: a crashed run left them.
export const orphanProjects = (instance: string, names: ReadonlyArray<string>, liveRunIds: ReadonlyArray<string>): ReadonlyArray<string> => {
  const phases: ReadonlyArray<RuntimePhase> = ["pre", "post"];
  const live = new Set(liveRunIds.flatMap((runId) => phases.flatMap((phase) => runtimeProjectName(instance, phase, runId) ?? [])));
  return ownedProjects(instance, names).filter((name) => !live.has(name));
};

export type PublishedPort = { readonly hostPort: string; readonly containerPort: number; readonly protocol: string };
export type ComposeService = {
  readonly name: string;
  // null: Compose names the container itself.
  readonly containerName: string | null;
  // Only ports with a fixed host port; a port Docker picks is not listed.
  readonly publishedPorts: ReadonlyArray<PublishedPort>;
  // Every port the service listens on in its container (`ports` targets and `expose`), ascending.
  readonly containerPorts: ReadonlyArray<number>;
  readonly bindSources: ReadonlyArray<string>;
  // Keys into ComposeModel.networks / .volumes (named volumes only).
  readonly networks: ReadonlyArray<string>;
  readonly volumes: ReadonlyArray<string>;
  // The service defines a healthcheck that is not disabled: `up --wait` then waits for it to pass.
  readonly hasHealthcheck: boolean;
};
// `name` is the name on the daemon; `isExternal`: Compose did not create it and will not remove it.
export type ComposeResource = { readonly key: string; readonly name: string; readonly isExternal: boolean };
export type ComposeModel = {
  readonly services: ReadonlyArray<ComposeService>;
  readonly networks: ReadonlyArray<ComposeResource>;
  readonly volumes: ReadonlyArray<ComposeResource>;
};

const normalizeAbsolute = (path: string): string | null => {
  if (!path.startsWith("/")) return null;
  const parts: string[] = [];
  for (const part of path.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === "..") parts.pop();
    else parts.push(part);
  }
  return `/${parts.join("/")}`;
};

// `path` is `dir` or inside it, after resolving `.` and `..` (symlinks are not resolved); relative paths are never inside.
export const isUnder = (path: string, dir: string): boolean => {
  const p = normalizeAbsolute(path);
  const d = normalizeAbsolute(dir);
  if (p === null || d === null) return false;
  return p === d || p.startsWith(d === "/" ? "/" : `${d}/`);
};

export type IsolationConflict = { readonly service: string; readonly setting: string };

// Anything here defeats the unique project name: two runs of the setup would collide, so they must run one at a time.
export const isolationConflicts = (model: ComposeModel, projectDir: string): ReadonlyArray<IsolationConflict> => {
  const externalIn = (resources: ReadonlyArray<ComposeResource>, key: string): ComposeResource | undefined =>
    resources.find((r) => r.key === key && r.isExternal);
  return model.services.flatMap((service): ReadonlyArray<IsolationConflict> => [
    ...(service.containerName === null ? [] : [{ service: service.name, setting: `container_name: ${service.containerName}` }]),
    ...service.publishedPorts.map((p) => ({ service: service.name, setting: `ports: ${p.hostPort}:${p.containerPort}/${p.protocol}` })),
    ...service.networks.flatMap((key) => externalIn(model.networks, key) ?? []).map((n) => ({ service: service.name, setting: `networks: ${n.key} is external (${n.name})` })),
    ...service.volumes.flatMap((key) => externalIn(model.volumes, key) ?? []).map((v) => ({ service: service.name, setting: `volumes: ${v.key} is external (${v.name})` })),
    ...service.bindSources.filter((source) => !isUnder(source, projectDir)).map((source) => ({ service: service.name, setting: `bind source ${source} is outside the project directory` })),
  ]);
};

export const WORKTREES_ROOT = "/home/factory/.t3/worktrees";

// Where the host daemon sees the same files at the same paths: the task worktrees, and CF_LIVE_ROOT when it is set.
export const hostVisibleRoots = (liveRoot: string | null): ReadonlyArray<string> =>
  liveRoot === null || liveRoot === "" ? [WORKTREES_ROOT] : [WORKTREES_ROOT, liveRoot];

export type HostVisibility = { readonly ok: true } | { readonly ok: false; readonly reason: string };

// A bind source the daemon cannot see is created empty on the host, silently. No bind mount, no constraint.
export const hostVisibility = (model: ComposeModel, projectDir: string, roots: ReadonlyArray<string>): HostVisibility => {
  const hasBindMounts = model.services.some((service) => service.bindSources.length > 0);
  if (!hasBindMounts || roots.some((root) => isUnder(projectDir, root))) return { ok: true };
  return {
    ok: false,
    reason: `project directory ${projectDir} is not under a host-visible root (${roots.join(", ")}); the daemon would create empty directories on the host for its bind mounts`,
  };
};

export type StartedService = { readonly name: string; readonly dnsName: string; readonly containerPorts: ReadonlyArray<number> };

export const startedServices = (model: ComposeModel): ReadonlyArray<StartedService> =>
  model.services.map((service) => ({ name: service.name, dnsName: service.name, containerPorts: service.containerPorts }));

// The networks the stack's own services sit on (an external network is not the stack's to join), by name on the daemon.
export const joinableNetworks = (model: ComposeModel): ReadonlyArray<string> => {
  const used = new Set(model.services.flatMap((service) => service.networks));
  const names = model.networks.filter((n) => !n.isExternal && used.has(n.key)).map((n) => n.name);
  return [...new Set(names)].sort();
};

export const REDACTED = "[redacted]";
export const MIN_SECRET_LENGTH = 8;

const escapeRegExp = (text: string): string => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// One pass, longest value first at each position, so a secret that holds another is replaced whole and the marker is never rescanned.
export const redactSecrets = (text: string, secrets: ReadonlyArray<string>): string => {
  const known = [...new Set(secrets)].filter((s) => s.length >= MIN_SECRET_LENGTH).sort((a, b) => b.length - a.length);
  if (known.length === 0) return text;
  return text.replace(new RegExp(known.map(escapeRegExp).join("|"), "g"), REDACTED);
};

const DOTENV_LINE = /^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_.-]*\s*=\s*(.*)$/;
const DOUBLE_QUOTED = /^"((?:[^"\\]|\\.)*)"/;
const SINGLE_QUOTED = /^'([^']*)'/;
const UNCLOSED_QUOTE = /^["'](.*)$/;
const ESCAPES: Readonly<Record<string, string>> = { n: "\n", t: "\t", r: "\r" };

const dotenvValue = (written: string): string => {
  const double = DOUBLE_QUOTED.exec(written);
  if (double) return double[1]!.replace(/\\(.)/g, (_m, c: string) => ESCAPES[c] ?? c);
  const single = SINGLE_QUOTED.exec(written);
  if (single) return single[1]!;
  const unclosed = UNCLOSED_QUOTE.exec(written);
  if (unclosed) return unclosed[1]!;
  return written.replace(/\s+#.*$/, "").trim();
};

// The values of a dotenv text (`KEY=value`, `export KEY=value`, quotes, `# comments`, blank lines); empty values are dropped.
export const dotenvValues = (text: string): ReadonlyArray<string> =>
  text.split(/\r?\n/).flatMap((line) => {
    const written = DOTENV_LINE.exec(line)?.[1];
    const value = written === undefined ? "" : dotenvValue(written.trim());
    return value === "" ? [] : [value];
  });

// --- runtime check (L61 task 3): the product's own stack is started before the acceptance agent and stopped after it ---
// The block `runtime` of a repo config, what a start or a plan means for the run, and the lock of setups that cannot run side by side.

export type RuntimeReadiness = "healthcheck" | "running";
export type RuntimeSettings = {
  readonly composeFiles: ReadonlyArray<string>;
  readonly profile: string | null;
  readonly envFile: string | null;
  readonly service: string;
  readonly readiness: RuntimeReadiness;
  readonly startTimeoutMinutes: number;
  readonly stopTimeoutMinutes: number;
  // Plain sentences the developer wrote: what must still hold on the merged base. Empty: the default check of `baselineChecks`.
  readonly baseline: ReadonlyArray<string>;
};
// off: the repo did not switch it on. invalid: it did, and the block cannot be used; the run stops and never falls back to off.
export type RuntimeConfig =
  | { readonly kind: "off" }
  | { readonly kind: "on"; readonly settings: RuntimeSettings }
  | { readonly kind: "invalid"; readonly problems: ReadonlyArray<string> };

const DEFAULT_START_MINUTES = 15;
const DEFAULT_STOP_MINUTES = 5;
const SERVICE_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;

type Field<T> = { readonly value: T } | { readonly problem: string };

const optionalText = (name: string, v: unknown): Field<string | null> =>
  v === undefined || v === null ? { value: null } : str(v) !== null ? { value: str(v) } : { problem: `runtime.${name} must be a non-empty text or null` };

// Compose would resolve a relative env file against the worktree, but redaction reads it from the server's own directory:
// its values would be started with and never redacted. So it must be absolute.
const envFileField = (v: unknown): Field<string | null> => {
  const text = optionalText("envFile", v);
  return "value" in text && text.value !== null && !text.value.startsWith("/")
    ? { problem: `runtime.envFile "${text.value}" must be an absolute path (its values are read to be redacted)` }
    : text;
};

const minutesField = (name: string, v: unknown, fallback: number): Field<number> => {
  if (v === undefined) return { value: fallback };
  return typeof v === "number" && Number.isFinite(v) && v > 0 && v <= RUNTIME_MAX_MINUTES
    ? { value: v }
    : { problem: `runtime.${name} must be a number above 0 and at most ${RUNTIME_MAX_MINUTES}` };
};

const composeFilesField = (v: unknown): Field<ReadonlyArray<string>> => {
  if (v === undefined || (Array.isArray(v) && v.length === 0)) return { problem: "runtime.composeFiles lists no Compose file" };
  if (!Array.isArray(v) || !v.every((f) => str(f) !== null)) return { problem: "runtime.composeFiles must be a list of file paths" };
  return { value: v as ReadonlyArray<string> };
};

const serviceField = (v: unknown): Field<string> => {
  if (str(v) === null) return { problem: "runtime.service names no service" };
  return SERVICE_NAME.test(v as string) ? { value: v as string } : { problem: `runtime.service "${String(v)}" is not a service name` };
};

const readinessField = (v: unknown): Field<RuntimeReadiness> => {
  if (v === undefined || v === "healthcheck") return { value: "healthcheck" };
  return v === "running" ? { value: "running" } : { problem: `runtime.readiness "${String(v)}" is neither "healthcheck" nor "running"` };
};

const baselineField = (v: unknown): Field<ReadonlyArray<string>> => {
  if (v === undefined) return { value: [] };
  return Array.isArray(v) && v.every((sentence) => typeof sentence === "string" && sentence.trim() !== "")
    ? { value: v as ReadonlyArray<string> }
    : { problem: "runtime.baseline must be a list of non-empty sentences" };
};

const problemOf = (field: Field<unknown>): ReadonlyArray<string> => ("problem" in field ? [field.problem] : []);

export const runtimeConfig = (raw: unknown): RuntimeConfig => {
  const cfg = asRecord(raw);
  const block = cfg.runtime;
  if (block === undefined || block === null) return { kind: "off" };
  if (typeof block !== "object" || Array.isArray(block)) return { kind: "invalid", problems: ["runtime must be an object"] };
  const o = block as Record<string, unknown>;
  if (o.enabled === undefined || o.enabled === false) return { kind: "off" };
  if (o.enabled !== true) return { kind: "invalid", problems: ["runtime.enabled must be true or false"] };
  const composeFiles = composeFilesField(o.composeFiles);
  const profile = optionalText("profile", o.profile);
  const envFile = envFileField(o.envFile);
  const service = serviceField(o.service);
  const readiness = readinessField(o.readiness);
  const start = minutesField("startTimeoutMinutes", o.startTimeoutMinutes, DEFAULT_START_MINUTES);
  const stop = minutesField("stopTimeoutMinutes", o.stopTimeoutMinutes, DEFAULT_STOP_MINUTES);
  const baseline = baselineField(o.baseline);
  const problems = [
    ...(cfg.acceptance === true ? [] : ["acceptance is off, and the acceptance agent is what judges the running product"]),
    ...[composeFiles, profile, envFile, service, readiness, start, stop, baseline].flatMap(problemOf),
  ];
  if (problems.length > 0) return { kind: "invalid", problems };
  return {
    kind: "on",
    settings: {
      composeFiles: (composeFiles as { value: ReadonlyArray<string> }).value,
      profile: (profile as { value: string | null }).value,
      envFile: (envFile as { value: string | null }).value,
      service: (service as { value: string }).value,
      readiness: (readiness as { value: RuntimeReadiness }).value,
      startTimeoutMinutes: (start as { value: number }).value,
      stopTimeoutMinutes: (stop as { value: number }).value,
      baseline: (baseline as { value: ReadonlyArray<string> }).value,
    },
  };
};

export const runtimeProblemsReason = (problems: ReadonlyArray<string>): string =>
  `runtime check is switched on but cannot be used: ${problems.join("; ")}`;

// What Compose computed for the setup at the task commit, against what the block promised.
export const runtimeModelProblems = (settings: RuntimeSettings, model: ComposeModel): ReadonlyArray<string> => {
  const service = model.services.find((s) => s.name === settings.service);
  if (service === undefined) {
    return [`service "${settings.service}" is not in the Compose model (services: ${model.services.map((s) => s.name).join(", ") || "none"})`];
  }
  return settings.readiness === "healthcheck" && !service.hasHealthcheck
    ? [`service "${settings.service}" defines no healthcheck: add one, or set runtime.readiness to "running" to accept a stack without it`]
    : [];
};

// Where the stack is started from: the implementer's worktree, which is also the Compose project directory.
export type RuntimeSetup = {
  readonly projectDir: string;
  readonly composeFiles: ReadonlyArray<string>;
  readonly profile: string | null;
  readonly envFile: string | null;
};
export const runtimeSetup = (settings: RuntimeSettings, worktree: string): RuntimeSetup => ({
  projectDir: worktree, composeFiles: settings.composeFiles, profile: settings.profile, envFile: settings.envFile,
});

// How far the check got: ready (plan) and started (start) are the two good ends.
export type RuntimeOutcome = "ready" | "started" | "failed" | "timedOut" | "unavailable" | "refused" | "invalid" | "joinFailed";
// go: judge the product. send-back: the product does not start at this commit, a failed acceptance round for the implementer.
// stop: cf cannot check at all (no Docker, no instance, a refused request, a model that breaks the block): the run stops, never a pass.
export type RuntimeVerdict = "go" | "send-back" | "stop";
export const runtimeVerdict = (outcome: RuntimeOutcome): RuntimeVerdict => {
  if (outcome === "ready" || outcome === "started") return "go";
  return outcome === "failed" || outcome === "timedOut" ? "send-back" : "stop";
};

// The failed acceptance result that sends a product that does not start back to the implementer (detail and tail are redacted).
export const startFailureResult = (
  commit: string, outcome: "failed" | "timedOut", readiness: RuntimeReadiness, detail: string, logTail: string,
): { readonly criterion: string; readonly met: false; readonly evidence: string } => ({
  criterion: `The product starts at commit ${commit} and is ${readiness === "healthcheck" ? "healthy" : "running"} (docker compose up --wait)`,
  met: false,
  evidence: [outcome === "timedOut" ? "The start timed out." : "The start failed.", detail, ...(logTail.trim() === "" ? [] : ["Log tail:", logTail])].filter((l) => l !== "").join("\n"),
});

// The services of a started stack as the acceptance agent reaches them: DNS name and container port.
export const runtimeServicesText = (services: ReadonlyArray<StartedService>): string =>
  services.map((s) => `- ${s.name}: ${s.containerPorts.length === 0 ? `${s.dnsName} (no port declared)` : s.containerPorts.map((p) => `${s.dnsName}:${p}`).join(", ")}`).join("\n");

export type RuntimeCheck = { readonly commit: string; readonly project: string; readonly services: ReadonlyArray<string>; readonly verdict: "passed" | "failed" };

// The lock of one repo's runtime (store value: the holder's run id, "" when free). Only setups whose isolationConflicts
// is not empty take it. A holder that is not live any more is dropped, so a crashed run cannot keep it.
export type RuntimeLockDecision = { readonly holder: string; readonly kind: "taken" | "kept" | "waits" | "dropped" };
export const runtimeLockDecision = (current: string | null, live: ReadonlySet<string>, runId: string): RuntimeLockDecision => {
  if (current === null || current === "") return { holder: runId, kind: "taken" };
  if (current === runId) return { holder: runId, kind: "kept" };
  return live.has(current) ? { holder: current, kind: "waits" } : { holder: runId, kind: "dropped" };
};
export const runtimeLockReleased = (current: string | null, runId: string): string => (current === runId || current === null ? "" : current);

// A port result that is not the wanted outcome, as one line (the port's own text, or what is missing on this host).
export const runtimeProblemText = (result: { readonly kind: "unavailable"; readonly missing: string } | { readonly kind: "failed" | "refused"; readonly reason: string }): string =>
  result.kind === "unavailable" ? `${result.missing} is missing` : result.reason;

// --- post-merge live check (L61 task 4): the product runs on the commit that is really on the base after the merge ---
// One check after every merge path. Its end is one of three verdicts; only `broken` shows the base is wrong, so only it opens a revert PR.

// How far the merged base could be put in front of the check: `ready` is the one good end.
export type PostBaseOutcome = "ready" | "no-live-root" | "not-on-base" | "worktree-failed";

// GitHub may set the merge commit, and the fetch may see it, a moment after the merge call returns: only `not-on-base` can
// change by waiting. No root and a failed worktree are the host's state, and `ready` is the end.
export const isPostBaseRetryable = (outcome: PostBaseOutcome): boolean => outcome === "not-on-base";

export type LiveCriterionResult = { readonly criterion: string; readonly isUserVisible: boolean; readonly met: boolean; readonly evidence: string };
export type LiveBaselineResult = { readonly check: string; readonly met: boolean; readonly evidence: string };
// What the live-check agent observed on the running merged base.
export type LiveReport = {
  readonly isLive: { readonly met: boolean; readonly evidence: string };
  readonly criteria: ReadonlyArray<LiveCriterionResult>;
  readonly baseline: ReadonlyArray<LiveBaselineResult>;
};

// The checks of the baseline the agent must report on: the developer's sentences, or the one default.
export const baselineChecks = (settings: Pick<RuntimeSettings, "service" | "baseline">): ReadonlyArray<string> =>
  settings.baseline.length > 0 ? settings.baseline : [`The service under test (${settings.service}) answers requests and is healthy`];

// The stage where the check ended, with what it saw there. Stages are in the order they run; only a failure or the report ends it.
export type PostMergeEnd =
  | { readonly stage: "base"; readonly outcome: Exclude<PostBaseOutcome, "ready">; readonly detail: string }
  | { readonly stage: "command"; readonly command: string; readonly tail: string }
  | { readonly stage: "plan"; readonly outcome: "failed" | "invalid" | "unavailable" | "refused"; readonly detail: string }
  | { readonly stage: "start"; readonly outcome: "failed" | "timedOut" | "unavailable" | "refused" | "joinFailed"; readonly detail: string }
  | { readonly stage: "agent"; readonly reason: string }
  | { readonly stage: "report"; readonly report: LiveReport; readonly criteria: number; readonly baseline: number };

export type PostMergeProblem = { readonly kind: "broken" | "cannot-judge"; readonly reason: string };
export type PostMergeVerdict = { readonly kind: "pass" } | PostMergeProblem;

const POST_MERGE_REASON_CHARS = 500;
const broken = (reason: string): PostMergeProblem => ({ kind: "broken", reason });
const cannotJudge = (reason: string): PostMergeProblem => ({ kind: "cannot-judge", reason });

const reportVerdict = (end: Extract<PostMergeEnd, { stage: "report" }>): PostMergeVerdict => {
  const { report } = end;
  const unmet = [
    ...(report.isLive.met ? [] : [`the change is not live on the merged base: ${report.isLive.evidence}`]),
    ...report.criteria.filter((c) => c.isUserVisible && !c.met).map((c) => `criterion not met: ${c.criterion}: ${c.evidence}`),
    ...report.baseline.filter((b) => !b.met).map((b) => `baseline check not met: ${b.check}: ${b.evidence}`),
  ];
  if (unmet.length > 0) return broken(cut(unmet.join("; "), POST_MERGE_REASON_CHARS));
  const gaps = [
    ...(report.criteria.length < end.criteria ? [`${report.criteria.length} of ${end.criteria} acceptance criteria reported`] : []),
    ...(report.baseline.length < end.baseline ? [`${report.baseline.length} of ${end.baseline} baseline checks reported`] : []),
    ...[report.isLive.evidence, ...report.criteria.map((c) => c.evidence), ...report.baseline.map((b) => b.evidence)]
      .filter((evidence) => evidence.trim() === "").map(() => "an item has no evidence"),
  ];
  return gaps.length > 0 ? cannotJudge(cut(`the report does not confirm everything: ${[...new Set(gaps)].join("; ")}`, POST_MERGE_REASON_CHARS)) : { kind: "pass" };
};

// Never a pass unless the command passed (or there is none), the stack started and the agent confirmed everything with evidence.
export const postMergeVerdict = (end: PostMergeEnd): PostMergeVerdict => {
  if (end.stage === "base") return cannotJudge(`the merged base cannot be put in front of the check (${end.outcome}): ${end.detail}`);
  if (end.stage === "command") return broken(`the post-merge command failed (${end.command}): ${cut(end.tail.trim().split("\n").slice(-3).join(" | "), 240)}`);
  if (end.stage === "plan") {
    return end.outcome === "failed" || end.outcome === "invalid"
      ? broken(`the product's setup cannot be read on the merged base: ${end.detail}`)
      : cannotJudge(`the runtime cannot be used (${end.outcome}): ${end.detail}`);
  }
  if (end.stage === "start") {
    return end.outcome === "failed" || end.outcome === "timedOut"
      ? broken(`the product does not ${end.outcome === "timedOut" ? "start in time" : "start"} on the merged base: ${end.detail}`)
      : cannotJudge(`the runtime cannot be used (${end.outcome}): ${end.detail}`);
  }
  if (end.stage === "agent") return cannotJudge(`the live-check agent did not report: ${end.reason}`);
  return reportVerdict(end);
};

// What the repo hold says (the operator reads it in `cf hold` and cf-watch alerts).
export const postMergeHoldReason = (problem: PostMergeProblem, prUrl: string): string =>
  problem.kind === "broken"
    ? `live check failed after merging ${prUrl}: ${problem.reason}`
    : `live check could not judge the base after merging ${prUrl}: ${problem.reason}`;

export const revertNoteText = (revertPr: string | null, isRequested: boolean): string =>
  revertPr !== null ? `revert PR ${revertPr}`
    : isRequested ? "revert requested via GitHub; PR not found yet, check open PRs"
    : "revert PR not opened (open one by hand)";

// The message the run stops with. A broken base names the revert PR; a base nobody could judge says that no revert was opened.
export const postMergeStopMessage = (problem: PostMergeProblem, prUrl: string, repo: string, revertNote: string | null): string =>
  problem.kind === "broken"
    ? `live check failed: ${prUrl} merged, ${revertNote ?? "revert PR not opened"}, ${repo} on hold (cf unhold ${repo})`
    : `live check could not judge: ${prUrl} merged, no revert PR opened, ${repo} on hold (cf unhold ${repo}): ${cut(problem.reason, 300)}`;

// ---------- watcher shifts (L63) ----------

export type ShiftWindow = { readonly name: string; readonly from: string; readonly to: string };
export type WatcherSettings = { readonly model: ModelRef; readonly shifts: ReadonlyArray<ShiftWindow> };
export type WatcherSettingsResult =
  | { readonly ok: true; readonly value: WatcherSettings }
  | { readonly ok: false; readonly reason: string };
// `until` is an ISO instant, or null for an override that never expires; `holder` is `cron`, a thread id or `none`.
export type ShiftOverride = { readonly until: string | null; readonly holder: string };
export type ShiftSchedule = { readonly timeZone: string; readonly shifts: ReadonlyArray<ShiftWindow> };
export type ActiveShift = { readonly name: string; readonly holder: string; readonly date: string };

export const CRON_HOLDER = "cron";
export const MANUAL_SHIFT = "manual";

const CLOCK = /^([01]\d|2[0-3]):([0-5]\d)$/;
const SHIFT_NAME = /^[a-z0-9][a-z0-9-]*$/;

const minutesOfDay = (clock: string): number => {
  const m = CLOCK.exec(clock);
  return m === null ? NaN : Number(m[1]) * 60 + Number(m[2]);
};

const nonEmpty = (v: unknown): v is string => typeof v === "string" && v.trim() !== "";

const shiftProblem = (raw: unknown, i: number): string | null => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  const where = `shifts[${i}]`;
  if (!nonEmpty(o.name) || !SHIFT_NAME.test(o.name)) return `${where}.name must be lowercase letters, digits and dashes`;
  if (!nonEmpty(o.from) || !CLOCK.test(o.from)) return `${where}.from must be HH:MM`;
  if (!nonEmpty(o.to) || !CLOCK.test(o.to)) return `${where}.to must be HH:MM`;
  if (o.from === o.to) return `${where} starts and ends at ${o.from}`;
  return null;
};

// config/watcher.json: `instanceId` and `model` of the agent, and the shift windows (the time zone is alerts.json's).
export const watcherSettings = (raw: unknown): WatcherSettingsResult => {
  const o = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  if (!nonEmpty(o.instanceId)) return { ok: false, reason: "watcher.json: instanceId must be a non-empty string" };
  if (!nonEmpty(o.model)) return { ok: false, reason: "watcher.json: model must be a non-empty string" };
  if (!Array.isArray(o.shifts) || o.shifts.length === 0) return { ok: false, reason: "watcher.json: shifts must be a non-empty list" };
  const shifts = o.shifts as ReadonlyArray<unknown>;
  for (const [i, shift] of shifts.entries()) {
    const problem = shiftProblem(shift, i);
    if (problem !== null) return { ok: false, reason: `watcher.json: ${problem}` };
  }
  const names = shifts.map((s) => (s as ShiftWindow).name);
  if (new Set(names).size !== names.length) return { ok: false, reason: "watcher.json: shift names must be unique" };
  return {
    ok: true,
    value: {
      model: { instanceId: o.instanceId, model: o.model },
      shifts: shifts.map((s) => ({ name: (s as ShiftWindow).name, from: (s as ShiftWindow).from, to: (s as ShiftWindow).to })),
    },
  };
};

type LocalTime = { readonly date: string; readonly yesterday: string; readonly minutes: number };

const localTime = (now: Date, timeZone: string): LocalTime => {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const part = (t: string): number => Number(parts.find((p) => p.type === t)?.value);
  const [y, mo, d] = [part("year"), part("month"), part("day")];
  return {
    date: new Date(Date.UTC(y, mo - 1, d)).toISOString().slice(0, 10),
    yesterday: new Date(Date.UTC(y, mo - 1, d - 1)).toISOString().slice(0, 10),
    minutes: part("hour") * 60 + part("minute"),
  };
};

const isWithin = (minutes: number, window: ShiftWindow): boolean => {
  const [from, to] = [minutesOfDay(window.from), minutesOfDay(window.to)];
  return from < to ? minutes >= from && minutes < to : minutes >= from || minutes < to;
};

// The shift window that covers `local` and the date it started on: a window that wraps midnight started yesterday after midnight.
const scheduledShift = (local: LocalTime, shifts: ReadonlyArray<ShiftWindow>): { readonly name: string; readonly date: string } | null => {
  const window = shifts.find((s) => isWithin(local.minutes, s));
  if (window === undefined) return null;
  const wraps = minutesOfDay(window.from) > minutesOfDay(window.to);
  return { name: window.name, date: wraps && local.minutes < minutesOfDay(window.to) ? local.yesterday : local.date };
};

// Who holds the shift at `now`: the schedule's shift held by `cron`, unless a manual override that has not expired says
// otherwise. An override outside every scheduled shift is the shift `manual`. Null: no shift and no override.
export const shiftAt = (now: Date, schedule: ShiftSchedule, override: ShiftOverride | null): ActiveShift | null => {
  const local = localTime(now, schedule.timeZone);
  const scheduled = scheduledShift(local, schedule.shifts);
  const until = override === null ? NaN : override.until === null ? Infinity : Date.parse(override.until);
  if (override !== null && until > now.getTime()) {
    return { name: scheduled?.name ?? MANUAL_SHIFT, holder: override.holder, date: scheduled?.date ?? local.date };
  }
  return scheduled === null ? null : { ...scheduled, holder: CRON_HOLDER };
};

// The shift an operator message from the chat bridge goes to: the open one (whoever holds it), else the shift `day` of today (the
// first of the schedule when it has no `day`): a message from the operator always reaches a thread (L68).
export const chatShift = (now: Date, schedule: ShiftSchedule, override: ShiftOverride | null): ActiveShift => {
  const open = shiftAt(now, schedule, override);
  if (open !== null) return open;
  const window = schedule.shifts.find((s) => s.name === "day") ?? schedule.shifts[0]!;
  return { name: window.name, holder: CRON_HOLDER, date: localTime(now, schedule.timeZone).date };
};

export const isCronShift = (shift: ActiveShift | null): boolean => shift !== null && shift.holder === CRON_HOLDER;

export const NO_OPEN_SHIFT = "no open shift";

// ---------- the shift thread (L64) ----------

// The one thread of a shift: its id is kept under this store key.
export const watcherThreadKey = (shift: ActiveShift): string => `cf/watcher/thread/${shift.name}/${shift.date}`;

// Starting the shift's thread is the one write of that key, and cf-watcher and cf-tg both do it (L69): whoever starts holds this
// lease for the shift. It outlives the slowest `t3 thread start` (the t3 CLI port's 2 min timeout) and runs out by itself if its holder dies.
export const watcherThreadLeaseKey = (shift: ActiveShift): string => `cf/watcher/thread-lease/${shift.name}/${shift.date}`;
export const THREAD_LEASE_MS = 150_000;

// A store lease: kept by one holder until `until`.
export type Lease = { readonly holder: string; readonly until: string };
// The lease after `holder` asked for it for `ttlMs`: kept as it is when another holder's has not run out, else this holder's.
export const leaseAfter = (current: Lease | null, holder: string, nowMs: number, ttlMs: number): Lease =>
  current !== null && current.holder !== holder && Date.parse(current.until) > nowMs
    ? current
    : { holder, until: new Date(nowMs + ttlMs).toISOString() };
export const releasedLease = (holder: string, nowMs: number): Lease => ({ holder, until: new Date(nowMs).toISOString() });

export const watcherThreadTitle = (shift: ActiveShift): string => `cf-watcher: ${shift.name} ${shift.date}`;

// What a tick saw of the shift's thread: `none` = no id stored for the shift; `gone` = the server says the thread does
// not exist; `unreadable` = the server could not be asked (down, timed out): the thread may well be alive.
export type ThreadSighting = "none" | "idle" | "busy" | "gone" | "unreadable";
export type ThreadAction = "start" | "wake" | "skip-busy" | "skip-unreadable" | "restart";

export type ThreadStatus = { readonly status: string; readonly hasActiveRun: boolean; readonly pendingRequests: number };

// Idle = the thread takes a message as a new turn at once. T3 0.1.12 (spike, L64): `completed`, `failed` and `interrupted`
// end a turn; `running` is in a turn and `waiting` has a background task pending (it starts another turn when that ends).
// A status nobody has seen counts as busy: a wake that piles up behind a turn is worse than a skipped tick.
const IDLE_THREAD_STATUSES: ReadonlyArray<string> = ["completed", "failed", "interrupted"];

export const isThreadIdle = (thread: ThreadStatus): boolean =>
  IDLE_THREAD_STATUSES.includes(thread.status) && !thread.hasActiveRun && thread.pendingRequests === 0;

// A second thread starts only when the first is known to be gone: an unreadable one may still be acting, and two
// watchers on one shift would answer the same gate twice.
export const threadAction = (sighting: ThreadSighting): ThreadAction =>
  sighting === "none" ? "start"
  : sighting === "idle" ? "wake"
  : sighting === "busy" ? "skip-busy"
  : sighting === "gone" ? "restart"
  : "skip-unreadable";

// The first message of a shift thread: the whole role, so a thread restarted in mid-shift knows what to read.
export const watcherStartBrief = (shift: ActiveShift, nowIso: string): string =>
  [
    `You are the cf watcher for the whole shift \`${shift.name}\` of ${shift.date}, holder \`cron\`. This thread is yours until the shift ends; started at ${nowIso}.`,
    "Run `git fetch origin main`, read `.ai_skills/watcher/SKILL.md` with `git show origin/main:.ai_skills/watcher/SKILL.md`, and play it exactly.",
    "A clock tick sends `wake: tick at <iso>` every 20 minutes: run one pass (sections 1-4) and end the turn. A message from a human is not a wake: answer it and act on it within section 3.",
    `Shift log key: \`cf/watcher/log/${shift.name}/${shift.date}\`; report key: \`cf/watcher/report/${shift.name}/${shift.date}\`. Shift windows: \`~/.t3/workflows/config/watcher.json\`, time zone: \`alerts.json\` there.`,
    `This thread may be a restart (the first one was lost): read the shift log first and do not redo what it records. Run the first pass now (tick at ${nowIso}) and end the turn.`,
  ].join("\n");

export const watcherWakeMessage = (nowIso: string): string => `wake: tick at ${nowIso}`;

// The PR body a human reads before merging: goal in one sentence, the implementer's summary, one line of checks.
// The full spec stays in the run (`cf show`); only failed acceptance criteria are listed.
export type PrBodyInput = {
  readonly id: string; readonly version: number; readonly goal: string; readonly summary: string;
  readonly verifyCommand: string; readonly commit: string; readonly e2eCommand: string | null;
  readonly reviewerModel: string; readonly reviewVerdict: string; readonly rounds: number;
  readonly accept: { readonly results: ReadonlyArray<{ readonly criterion: string; readonly met: boolean }> } | null;
  readonly runtime: RuntimeCheck | null;
};
export const firstSentence = (s: string): string => {
  const flat = s.replace(/\s+/g, " ").trim();
  const m = /^(.+?[.!?])(?:\s|$)/.exec(flat);
  return cut(m === null ? flat : m[1], 200);
};
export const prBody = (b: PrBodyInput): string => {
  const failed = b.accept === null ? [] : b.accept.results.filter((x) => !x.met);
  const checks = [
    `verify ✅ \`${b.verifyCommand}\` at ${b.commit.slice(0, 7)}`,
    ...(b.e2eCommand === null ? [] : [`e2e ✅ \`${b.e2eCommand}\``]),
    `review ${b.reviewVerdict} (${b.reviewerModel}, ${b.rounds} round${b.rounds === 1 ? "" : "s"})`,
    ...(b.accept === null ? [] : [`acceptance ${b.accept.results.length - failed.length}/${b.accept.results.length}`]),
    ...(b.runtime === null ? [] : [`local stack ${b.runtime.verdict === "passed" ? "✅" : "❌"} (${b.runtime.project})`]),
  ];
  return [
    firstSentence(b.goal), "", "## Summary", b.summary.trim(), "",
    `Checks: ${checks.join(" · ")}`,
    ...(failed.length === 0 ? [] : ["", "Acceptance not met:", bullets(failed.map((x) => x.criterion))]),
    "", `Task ${b.id} (\`cf@${b.version}\`)`, "", "🤖 Generated with [Claude Code](https://claude.com/claude-code)",
  ].join("\n");
};

// ---------- cf-pr-sync (L81): end a review wait whose PR is already merged or closed on GitHub ----------

// An open review question of a live cf run: the PR gate's `human-<k>` ask with its pull request link.
export type ReviewQuestion = { readonly runId: string; readonly name: string; readonly url: string; readonly repo: string };
export type SyncRun = { readonly id: string; readonly status: string; readonly tags: ReadonlyArray<string> };
export type SyncQuestion = {
  readonly runId: string;
  readonly name: string;
  readonly links: ReadonlyArray<{ readonly label: string; readonly url: string }>;
};

// The repo of a cf run: its tags are ["cf", <repo>, <task id>, ...] (the pipeline sets them first thing).
const cfRepoOf = (run: SyncRun): string | null => (run.tags[0] === "cf" && run.tags[1] !== undefined && run.tags[1] !== "" ? run.tags[1] : null);

// Which open questions this pass may look at: `human-<k>` asks that carry a "Pull request" link, of runs that are live and cf's.
// A question of any other kind, of an ended run or of another workflow is not the sync's business.
export const reviewQuestions = (questions: ReadonlyArray<SyncQuestion>, runs: ReadonlyArray<SyncRun>): ReadonlyArray<ReviewQuestion> => {
  const repoOf = new Map(runs.filter((r) => isLiveStatus(r.status)).flatMap((r) => { const repo = cfRepoOf(r); return repo === null ? [] : [[r.id, repo] as const]; }));
  return questions.flatMap((q) => {
    const repo = repoOf.get(q.runId);
    const link = q.links.find((l) => l.label === "Pull request");
    return repo === undefined || link === undefined || !/^human-\d+$/.test(q.name) ? [] : [{ runId: q.runId, name: q.name, url: link.url, repo }];
  });
};

// At most `maxReads` of the questions are read this pass, the rest wait for a later one. The window starts `start` places into
// the list sorted by run and name (the pass passes its minute count), so a long list is read in turns and no question starves.
export const readWindow = (
  questions: ReadonlyArray<ReviewQuestion>, maxReads: number, start: number,
): { readonly read: ReadonlyArray<ReviewQuestion>; readonly deferred: ReadonlyArray<ReviewQuestion> } => {
  const sorted = [...questions].sort((a, b) => (a.runId + a.name < b.runId + b.name ? -1 : 1));
  const from = sorted.length === 0 ? 0 : ((start % sorted.length) + sorted.length) % sorted.length;
  const turned = [...sorted.slice(from), ...sorted.slice(0, from)];
  return { read: turned.slice(0, maxReads), deferred: turned.slice(maxReads) };
};

// What a pass read of one question's PR: GitHub's state, or `unknown` (the read failed, the PR was not found, no checkout to read it from).
export type SyncState = "open" | "merged" | "closed" | "unknown";

// Only a PR GitHub says is merged or closed ends the wait; open, unknown and anything else never does.
export const syncWithdrawals = (
  reads: ReadonlyArray<{ readonly question: ReviewQuestion; readonly state: SyncState }>,
): ReadonlyArray<ReviewQuestion> => reads.filter((r) => r.state === "merged" || r.state === "closed").map((r) => r.question);
