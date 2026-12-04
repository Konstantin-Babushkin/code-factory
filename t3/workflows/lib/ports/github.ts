// The GitHub port (cf-ports task 6, L59): every pull-request call of the pipeline goes through here. Two mechanisms hide
// behind it. T3.pullRequests (handed in as `effects`; T3 0.1.12 types only `act` and `wait`) does ready, merge, close,
// revert and the wait for checks. `gh`, spawned in this file only, does create and every read (state, draft,
// mergeability, checks with names and links, reviews, comments, the revert PR lookup): ASSUMPTION that
// T3.pullRequests.read returns all of that stays unchecked until the live contract (tasks 7 and 10), so reads stay on
// `gh`, whose output is recorded in t3/tests/fixtures/gh/<version>/ and parsed here.
// Promise methods are plain I/O; Flow methods are T3 effects and run only inside a step. A refused `act` is an engine
// failure that only a step can catch (T3's `step.try`), so `merge` and `revert` run their own journaled steps (the
// names the pipeline gives them) and return what happened as a value: a merge GitHub refuses is `conflict` or `failed`.
// ready, close and `mergeWithinStep` are for a step the caller owns: a refusal fails that step.
// The pure decisions (what a refused merge means, the revert PR pick) are policy.ts; the real adapter and the fake
// (t3/tests/fakes/github.ts) run one contract suite (t3/tests/contract/github.contract.ts).
import { execFile } from "node:child_process";
import type * as PolicyModule from "../policy.ts";
import type { Engine, Flow, PullRequestEffects, PullRequestRef, PullRequestStanding, Sch } from "./engine.ts";

export type PrState = "open" | "merged" | "closed";
export type Mergeability = "mergeable" | "conflicting" | "unknown";
export type MergeStatus = "clean" | "dirty" | "behind" | "blocked" | "unstable" | "unknown" | "other";
export type CheckState = "passing" | "failing" | "pending" | "skipped";
export type ReviewState = "approved" | "changes-requested" | "commented" | "dismissed" | "pending";

export type PrCheck = { readonly name: string; readonly state: CheckState; readonly link: string };
export type PrReview = { readonly state: ReviewState; readonly author: string; readonly body: string; readonly submittedAt: string };
// path and line are null for a comment in the conversation; line is null for an inline comment on an outdated diff.
export type PrComment = {
  readonly author: string;
  readonly body: string;
  readonly createdAt: string;
  readonly path: string | null;
  readonly line: number | null;
};
export type PrView = {
  readonly url: string;
  readonly state: PrState;
  readonly isDraft: boolean;
  readonly mergeability: Mergeability;
  readonly mergeStatus: MergeStatus;
  readonly mergeCommit: string | null;
  readonly reviews: ReadonlyArray<PrReview>;
  readonly comments: ReadonlyArray<PrComment>;
};

export type PrFailure = PolicyModule.PrFailure;
export type ReadPrResult = { readonly kind: "read"; readonly pr: PrView } | PrFailure;
export type ReadChecksResult = { readonly kind: "read"; readonly checks: ReadonlyArray<PrCheck> } | PrFailure;
export type CreatePrResult = { readonly kind: "created"; readonly url: string } | { readonly kind: "failed"; readonly reason: string };
export type FindPrResult = { readonly kind: "found"; readonly url: string } | PrFailure;
export type ReadyResult = { readonly kind: "ready" } | PrFailure;
// What a merge came to. `reason` is GitHub's own refusal text.
export type MergeResult =
  | { readonly kind: "merged" }
  | { readonly kind: "conflict"; readonly reason: string }
  | { readonly kind: "failed"; readonly reason: string };
// What the one-step merge journals: GitHub's verdict on the attempt and, unless it merged, its refusal text.
export type JournaledMerge = { readonly kind: "merged" | "conflict" | "failed"; readonly reason: string };
export type MergeWithinStepResult = { readonly kind: "merged" } | PrFailure;
export type CloseResult = { readonly kind: "closed" } | PrFailure;
export type RevertResult = { readonly kind: "requested" } | { readonly kind: "failed"; readonly reason: string };
export type MergeRefusal = { readonly kind: "merged" } | { readonly kind: "conflict" } | PrFailure;

// What `cf merge-batch` (L82) reads and does besides the pipeline's own calls. `files` holds every path the PR touches, a renamed
// file under both its names.
export type PrChange = {
  readonly number: number;
  readonly title: string;
  readonly body: string;
  readonly state: PrState;
  readonly isDraft: boolean;
  readonly baseRef: string;
  readonly headRef: string;
  readonly files: ReadonlyArray<string>;
};
export type ReadChangeResult = { readonly kind: "read"; readonly change: PrChange } | PrFailure;
export type MergeMessageResult = { readonly kind: "merged" } | { readonly kind: "refused"; readonly reason: string };
export type DispatchResult = { readonly kind: "dispatched" } | { readonly kind: "failed"; readonly reason: string };
export type WorkflowRunInfo = { readonly id: number; readonly status: string; readonly conclusion: string; readonly url: string };
export type WorkflowRunsResult = { readonly kind: "read"; readonly runs: ReadonlyArray<WorkflowRunInfo> } | PrFailure;

export type CreatePrArgs = {
  readonly cwd: string;
  readonly base: string;
  readonly head: string;
  readonly title: string;
  readonly body: string;
  readonly isDraft: boolean;
};

export interface GitHubPort {
  createPr(args: CreatePrArgs): Promise<CreatePrResult>;
  // The PR of a branch (any state gh finds for it), read from the repository at `cwd`.
  findPrForBranch(cwd: string, branch: string): Promise<FindPrResult>;
  // With `since` (ISO time), only the reviews and comments written after it.
  // No checks: a token that cannot read them (statusCheckRollup) still reads the state, reviews and comments.
  readPr(pr: PullRequestRef, options?: { readonly since?: string }): Promise<ReadPrResult>;
  readChecks(pr: PullRequestRef): Promise<ReadChecksResult>;
  // GitHub creates the revert PR asynchronously: looks a few times for the open one that reverts `pr`.
  findRevertPr(pr: PullRequestRef, prTitle: string): Promise<FindPrResult>;
  // After a refused merge: what the refusal means (re-reads until GitHub knows the mergeability).
  explainMergeRefusal(pr: PullRequestRef, refusal: string): Promise<MergeRefusal>;
  // The PR's title, body and every file it changes: what a squash message and the paths of a workflow filter need.
  readChange(pr: PullRequestRef): Promise<ReadChangeResult>;
  // Merges (squash or merge commit) with this commit message (`gh pr merge --squash|--merge --subject --body`), which T3.pullRequests.act cannot carry. A refusal
  // is data, not a failure: the caller reads why with `explainMergeRefusal`. Plain I/O: not journaled, so a caller runs it inside its own step.
  mergeWithMessage(pr: PullRequestRef, method: "squash" | "merge", message: { readonly subject: string; readonly body: string }): Promise<MergeMessageResult>;
  // `gh workflow run <file> --ref <ref>`, in the repository at `project`.
  dispatchWorkflow(project: string, file: string, ref: string): Promise<DispatchResult>;
  // The dispatched runs of a workflow file on `ref`, newest first.
  listWorkflowRuns(project: string, file: string, ref: string): Promise<WorkflowRunsResult>;
  // Only a draft is marked; a PR that is not a draft is ready already.
  markReady(pr: PullRequestRef): Flow<ReadyResult>;
  // The whole merge in ONE journaled step `step`. The refusal is caught inside the step (`engine.attempt`) and read
  // there, so what is journaled is the verdict, and the port knows no other step of the pipeline.
  mergeInOneStep(pr: PullRequestRef, mergeMethod: string, step: string): Flow<MergeResult>;
  // The same merge inside a step the caller owns: GitHub's refusal fails that step.
  mergeWithinStep(pr: PullRequestRef, mergeMethod: string): Flow<MergeWithinStepResult>;
  close(pr: PullRequestRef): Flow<CloseResult>;
  // Asks GitHub for a revert PR in its own step `step`; the PR shows up later (`findRevertPr`).
  revert(pr: PullRequestRef, step: string): Flow<RevertResult>;
  // null = the wait timed out.
  waitForChecks(name: string, pr: PullRequestRef, timeout: string): Flow<PullRequestStanding | null>;
}

export type GhRun = { readonly code: number; readonly stdout: string; readonly stderr: string };
export type GhRunner = (args: ReadonlyArray<string>, cwd: string) => Promise<GhRun>;

const GH_TIMEOUT_MS = 2 * 60 * 1000;
const GH_MAX_BUFFER = 64 * 1024 * 1024;

// Stryker disable all: a process spawn has no mutant a test could kill without a network; the live contract covers it.
export const execGh: GhRunner = (args, cwd) =>
  new Promise<GhRun>((resolve) => {
    execFile("gh", [...args], { cwd, maxBuffer: GH_MAX_BUFFER, timeout: GH_TIMEOUT_MS }, (error, stdout, stderr) => {
      const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
      resolve({ code, stdout, stderr });
    });
  });
// Stryker restore all

export type GitHubConfig = {
  // policy.ts comes in as an argument (a static import would be served from the T3 module cache after a change there).
  readonly policy: typeof PolicyModule;
  readonly effects: PullRequestEffects;
  // The steps `merge` and `revert` journal, and the promise a step body runs its reads in.
  readonly engine: Pick<Engine, "step" | "stepTry" | "attempt" | "promise">;
  readonly schemas: { readonly void: Sch<void>; readonly mergeVerdict: Sch<JournaledMerge> };
  readonly gh?: GhRunner;
  readonly pause?: (seconds: number) => Promise<void>;
};

const VIEW_FIELDS = "state,isDraft,mergeable,mergeStateStatus,mergeCommit,reviews,comments,url";
const CHECK_FIELDS = "name,state,link,bucket";
const REVERT_SEARCH_FIELDS = "url,title,body";
const CHANGE_FIELDS = "number,title,body,state,isDraft,baseRefName,headRefName";
const RUN_FIELDS = "databaseId,status,conclusion,url";
const RUN_LIMIT = "20";
const READS_UNTIL_MERGEABILITY_KNOWN = 6;
const REVERT_LOOKUPS = 6;
const PAUSE_BETWEEN_READS_SECONDS = 10;
const REVERT_SEARCH_LIMIT = "30";
const INLINE_PER_PAGE = 100;
const REASON_LIMIT = 800;

const NOT_FOUND = /no pull requests found|could not resolve to a pullrequest/i;
const NO_CHECKS = /no checks reported/i;
const PR_URL = /^https:\/\/github\.com\/([^/]+)\/([^/]+)\/pull\/(\d+)$/;

type Json = Record<string, unknown>;
const asRecord = (v: unknown): Json => (typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Json) : {});
const asList = (v: unknown): ReadonlyArray<unknown> => (Array.isArray(v) ? v : []);
const text = (v: unknown): string => (typeof v === "string" ? v : "");
const parseJson = (raw: string): unknown => {
  try {
    return JSON.parse(raw) as unknown;
  } catch {
    return undefined;
  }
};

const STATES: Readonly<Record<string, PrState>> = { OPEN: "open", MERGED: "merged", CLOSED: "closed" };
const MERGEABILITY: Readonly<Record<string, Mergeability>> = { MERGEABLE: "mergeable", CONFLICTING: "conflicting", UNKNOWN: "unknown" };
const MERGE_STATUS: Readonly<Record<string, MergeStatus>> = {
  CLEAN: "clean", DIRTY: "dirty", BEHIND: "behind", BLOCKED: "blocked", UNSTABLE: "unstable", UNKNOWN: "unknown",
};
const REVIEW_STATE: Readonly<Record<string, ReviewState>> = {
  APPROVED: "approved", CHANGES_REQUESTED: "changes-requested", COMMENTED: "commented", DISMISSED: "dismissed", PENDING: "pending",
};
const CHECK_STATE: Readonly<Record<string, CheckState>> = { pass: "passing", fail: "failing", cancel: "failing", pending: "pending", skipping: "skipped" };

type PrBase = Omit<PrView, "checks" | "comments"> & { readonly conversation: ReadonlyArray<PrComment> };

const parseBase = (raw: string): PrBase | null => {
  const d = asRecord(parseJson(raw));
  const state = STATES[text(d.state)];
  if (state === undefined) return null;
  const oid = text(asRecord(d.mergeCommit).oid);
  return {
    url: text(d.url),
    state,
    isDraft: d.isDraft === true,
    mergeability: MERGEABILITY[text(d.mergeable)] ?? "unknown",
    mergeStatus: MERGE_STATUS[text(d.mergeStateStatus)] ?? "other",
    mergeCommit: oid === "" ? null : oid,
    reviews: asList(d.reviews).map(asRecord).map((r): PrReview => ({
      state: REVIEW_STATE[text(r.state)] ?? "commented",
      author: text(asRecord(r.author).login),
      body: text(r.body),
      submittedAt: text(r.submittedAt),
    })),
    conversation: asList(d.comments).map(asRecord).map((c): PrComment => ({
      author: text(asRecord(c.author).login), body: text(c.body), createdAt: text(c.createdAt), path: null, line: null,
    })),
  };
};

const parseChecks = (raw: string): ReadonlyArray<PrCheck> | null => {
  const list = parseJson(raw);
  if (!Array.isArray(list)) return null;
  return list.map(asRecord).map((c): PrCheck => ({
    name: text(c.name), state: CHECK_STATE[text(c.bucket)] ?? "pending", link: text(c.link),
  }));
};

// `gh api --paginate --slurp` answers one array holding each page's array of comments.
const parseInline = (raw: string): ReadonlyArray<PrComment> | null => {
  const pages = parseJson(raw);
  if (!Array.isArray(pages) || !pages.every(Array.isArray)) return null;
  return pages.flat().map(asRecord).map((c): PrComment => {
    const line = c.line ?? c.original_line;
    return {
      author: text(asRecord(c.user).login),
      body: text(c.body),
      createdAt: text(c.created_at),
      path: text(c.path),
      line: typeof line === "number" ? line : null,
    };
  });
};

// `gh api --paginate --slurp .../pulls/<n>/files` answers one array holding each page's array of files.
const parseFiles = (raw: string): ReadonlyArray<string> | null => {
  const pages = parseJson(raw);
  if (!Array.isArray(pages) || !pages.every(Array.isArray)) return null;
  return [...new Set(pages.flat().map(asRecord).flatMap((f) => [text(f.filename), text(f.previous_filename)]).filter((p) => p !== ""))];
};

const parseRuns = (raw: string): ReadonlyArray<WorkflowRunInfo> | null => {
  const list = parseJson(raw);
  if (!Array.isArray(list)) return null;
  return list.map(asRecord).map((r): WorkflowRunInfo => ({ id: typeof r.databaseId === "number" ? r.databaseId : 0, status: text(r.status), conclusion: text(r.conclusion), url: text(r.url) }));
};

const parseRevertCandidates = (raw: string): ReadonlyArray<PolicyModule.PrListItem> | null => {
  const list = parseJson(raw);
  if (!Array.isArray(list)) return null;
  return list.map(asRecord).map((x) => ({ url: text(x.url), title: text(x.title), body: text(x.body) }));
};

const lastUrlLine = (out: string): string | null => out.trim().split("\n").filter((l) => l.startsWith("http")).pop()?.trim() ?? null;

const sleepSeconds = (seconds: number): Promise<void> => new Promise((resolve) => { setTimeout(resolve, seconds * 1000); });

export const createGitHub = (cfg: GitHubConfig): GitHubPort => {
  const P = cfg.policy;
  const gh = cfg.gh ?? execGh;
  const pause = cfg.pause ?? sleepSeconds;

  const failed = (what: string, run: GhRun): { readonly kind: "failed"; readonly reason: string } =>
    ({ kind: "failed", reason: `${what} failed (exit ${run.code}): ${P.tail((run.stderr || run.stdout).trim(), REASON_LIMIT)}` });
  const isNotFound = (run: GhRun): boolean => NOT_FOUND.test(run.stderr) || NOT_FOUND.test(run.stdout);

  const readBase = async (pr: PullRequestRef): Promise<{ readonly kind: "read"; readonly base: PrBase } | PrFailure> => {
    const run = await gh(["pr", "view", pr.url, "--json", VIEW_FIELDS], pr.project);
    if (run.code !== 0) return isNotFound(run) ? { kind: "not-found" } : failed("gh pr view", run);
    const base = parseBase(run.stdout);
    return base === null ? { kind: "failed", reason: `gh pr view gave an unreadable answer: ${P.tail(run.stdout, REASON_LIMIT)}` } : { kind: "read", base };
  };

  const readChecks = async (pr: PullRequestRef): Promise<ReadChecksResult> => {
    const run = await gh(["pr", "checks", pr.url, "--json", CHECK_FIELDS], pr.project);
    const checks = parseChecks(run.stdout);
    if (checks !== null) return { kind: "read", checks };
    if (NO_CHECKS.test(run.stderr) || NO_CHECKS.test(run.stdout)) return { kind: "read", checks: [] };
    return isNotFound(run) ? { kind: "not-found" } : failed("gh pr checks", run);
  };

  const readInline = async (pr: PullRequestRef): Promise<{ readonly kind: "read"; readonly comments: ReadonlyArray<PrComment> } | PrFailure> => {
    const match = PR_URL.exec(pr.url);
    if (match === null) return { kind: "failed", reason: `not a pull request URL: ${pr.url}` };
    const run = await gh(["api", "--paginate", "--slurp", `repos/${match[1]}/${match[2]}/pulls/${match[3]}/comments?per_page=${INLINE_PER_PAGE}`], pr.project);
    if (run.code !== 0) return isNotFound(run) ? { kind: "not-found" } : failed("gh api comments", run);
    const comments = parseInline(run.stdout);
    return comments === null ? { kind: "failed", reason: `gh api gave an unreadable answer: ${P.tail(run.stdout, REASON_LIMIT)}` } : { kind: "read", comments };
  };

  const readPr = async (pr: PullRequestRef, options: { readonly since?: string } = {}): Promise<ReadPrResult> => {
    const [base, inline] = await Promise.all([readBase(pr), readInline(pr)]);
    if (base.kind !== "read") return base;
    if (inline.kind !== "read") return inline;
    const since = options.since;
    const isNew = (at: string): boolean => since === undefined || at > since;
    const { conversation, ...rest } = base.base;
    return {
      kind: "read",
      pr: {
        ...rest,
        reviews: rest.reviews.filter((r) => isNew(r.submittedAt)),
        comments: [...conversation, ...inline.comments].filter((c) => isNew(c.createdAt)),
      },
    };
  };

  const createPr = async (a: CreatePrArgs): Promise<CreatePrResult> => {
    const run = await gh(["pr", "create", ...(a.isDraft ? ["--draft"] : []), "--base", a.base, "--head", a.head,
      "--title", a.title, "--body", a.body], a.cwd);
    if (run.code !== 0) return failed("gh pr create", run);
    const url = lastUrlLine(run.stdout);
    return url === null ? { kind: "failed", reason: `gh pr create printed no URL: ${P.tail(run.stdout, REASON_LIMIT)}` } : { kind: "created", url };
  };

  const findPrForBranch = async (cwd: string, branch: string): Promise<FindPrResult> => {
    const run = await gh(["pr", "view", branch, "--json", "url"], cwd);
    if (run.code !== 0) return isNotFound(run) ? { kind: "not-found" } : failed("gh pr view", run);
    const url = text(asRecord(parseJson(run.stdout)).url);
    return url.startsWith("http") ? { kind: "found", url } : { kind: "failed", reason: `gh pr view gave no URL: ${P.tail(run.stdout, REASON_LIMIT)}` };
  };

  const findRevertPr = async (pr: PullRequestRef, prTitle: string): Promise<FindPrResult> => {
    const number = pr.url.split("/").pop() ?? "";
    let lastFailure: PrFailure = { kind: "not-found" };
    for (let i = 0; i < REVERT_LOOKUPS; i++) {
      if (i > 0) await pause(PAUSE_BETWEEN_READS_SECONDS);
      const run = await gh(["pr", "list", "--state", "open", "--search", "Revert in:title", "--limit", REVERT_SEARCH_LIMIT,
        "--json", REVERT_SEARCH_FIELDS], pr.project);
      const candidates = run.code === 0 ? parseRevertCandidates(run.stdout) : null;
      if (candidates === null) {
        lastFailure = failed("gh pr list", run);
        continue;
      }
      lastFailure = { kind: "not-found" };
      const url = P.pickRevertPr(candidates, number, prTitle);
      if (url !== null) return { kind: "found", url };
    }
    return lastFailure;
  };

  const explainMergeRefusal = async (pr: PullRequestRef, refusal: string): Promise<MergeRefusal> => {
    let last: { readonly kind: "read"; readonly base: PrBase } | PrFailure = { kind: "not-found" };
    for (let i = 0; i < READS_UNTIL_MERGEABILITY_KNOWN; i++) {
      if (i > 0) await pause(PAUSE_BETWEEN_READS_SECONDS);
      last = await readBase(pr);
      if (last.kind !== "read" || last.base.mergeability !== "unknown") break;
    }
    if (last.kind !== "read") return last;
    const outcome = P.mergeOutcomeOf({ state: last.base.state, mergeability: last.base.mergeability, mergeStatus: last.base.mergeStatus }, refusal);
    if (outcome === "other") return { kind: "failed", reason: `merge refused: ${P.tail(refusal, REASON_LIMIT)}` };
    return { kind: outcome };
  };

  const readChange = async (pr: PullRequestRef): Promise<ReadChangeResult> => {
    const match = PR_URL.exec(pr.url);
    if (match === null) return { kind: "failed", reason: `not a pull request URL: ${pr.url}` };
    const [view, files] = await Promise.all([
      gh(["pr", "view", pr.url, "--json", CHANGE_FIELDS], pr.project),
      gh(["api", "--paginate", "--slurp", `repos/${match[1]}/${match[2]}/pulls/${match[3]}/files?per_page=${INLINE_PER_PAGE}`], pr.project),
    ]);
    if (view.code !== 0) return isNotFound(view) ? { kind: "not-found" } : failed("gh pr view", view);
    if (files.code !== 0) return isNotFound(files) ? { kind: "not-found" } : failed("gh api files", files);
    const d = asRecord(parseJson(view.stdout));
    const state = STATES[text(d.state)];
    const paths = parseFiles(files.stdout);
    if (state === undefined || typeof d.number !== "number") return { kind: "failed", reason: `gh pr view gave an unreadable answer: ${P.tail(view.stdout, REASON_LIMIT)}` };
    if (paths === null) return { kind: "failed", reason: `gh api gave an unreadable answer: ${P.tail(files.stdout, REASON_LIMIT)}` };
    return { kind: "read", change: { number: d.number, title: text(d.title), body: text(d.body), state, isDraft: d.isDraft === true, baseRef: text(d.baseRefName), headRef: text(d.headRefName), files: paths } };
  };

  const mergeWithMessage = async (pr: PullRequestRef, method: "squash" | "merge", message: { readonly subject: string; readonly body: string }): Promise<MergeMessageResult> => {
    const run = await gh(["pr", "merge", pr.url, `--${method}`, "--subject", message.subject, "--body", message.body], pr.project);
    return run.code === 0 ? { kind: "merged" } : { kind: "refused", reason: failed("gh pr merge", run).reason };
  };

  const dispatchWorkflow = async (project: string, file: string, ref: string): Promise<DispatchResult> => {
    const run = await gh(["workflow", "run", file, "--ref", ref], project);
    return run.code === 0 ? { kind: "dispatched" } : failed("gh workflow run", run);
  };

  const listWorkflowRuns = async (project: string, file: string, ref: string): Promise<WorkflowRunsResult> => {
    const run = await gh(["run", "list", "--workflow", file, "--branch", ref, "--event", "workflow_dispatch", "--limit", RUN_LIMIT, "--json", RUN_FIELDS], project);
    if (run.code !== 0) return isNotFound(run) ? { kind: "not-found" } : failed("gh run list", run);
    const runs = parseRuns(run.stdout);
    return runs === null ? { kind: "failed", reason: `gh run list gave an unreadable answer: ${P.tail(run.stdout, REASON_LIMIT)}` } : { kind: "read", runs };
  };

  function* markReady(pr: PullRequestRef): Flow<ReadyResult> {
    const read = yield* cfg.engine.promise(() => readBase(pr));
    if (read.kind !== "read") return read;
    if (!read.base.isDraft) return { kind: "ready" };
    yield* cfg.effects.act(pr, "ready");
    return { kind: "ready" };
  }

  function* mergeWithinStep(pr: PullRequestRef, mergeMethod: string): Flow<MergeWithinStepResult> {
    const read = yield* cfg.engine.promise(() => readBase(pr));
    if (read.kind !== "read") return read;
    if (read.base.state === "merged") return { kind: "merged" };
    yield* cfg.effects.act(pr, "merge", { mergeMethod });
    return { kind: "merged" };
  }

  function* mergeInOneStep(pr: PullRequestRef, mergeMethod: string, step: string): Flow<MergeResult> {
    const verdict = yield* cfg.engine.step(step, cfg.schemas.mergeVerdict, function* () {
      const tried = yield* cfg.engine.attempt(() => mergeWithinStep(pr, mergeMethod));
      const refusal = tried.outcome === "failed" ? tried.reason : tried.value.kind === "merged" ? null : P.prFailureText(tried.value);
      if (refusal === null) return { kind: "merged", reason: "" } as const;
      const explained = P.mergeVerdictText(yield* cfg.engine.promise(() => explainMergeRefusal(pr, refusal)));
      return { kind: explained === "other" ? "failed" : explained, reason: refusal } as const;
    });
    return verdict.kind === "merged" ? { kind: "merged" } : { kind: verdict.kind, reason: verdict.reason };
  }

  function* close(pr: PullRequestRef): Flow<CloseResult> {
    const read = yield* cfg.engine.promise(() => readBase(pr));
    if (read.kind !== "read") return read;
    if (read.base.state === "closed") return { kind: "closed" };
    yield* cfg.effects.act(pr, "close");
    return { kind: "closed" };
  }

  function* revert(pr: PullRequestRef, step: string): Flow<RevertResult> {
    const tried = yield* cfg.engine.stepTry(step, cfg.schemas.void, function* () {
      yield* cfg.effects.act(pr, "revert");
    });
    return tried.outcome === "done" ? { kind: "requested" } : { kind: "failed", reason: tried.reason };
  }

  function* waitForChecks(name: string, pr: PullRequestRef, timeout: string): Flow<PullRequestStanding | null> {
    return yield* cfg.effects.waitForChecks(name, pr, timeout);
  }

  return {
    createPr, findPrForBranch, readPr, readChecks, findRevertPr, explainMergeRefusal, readChange, mergeWithMessage, dispatchWorkflow, listWorkflowRuns, markReady, mergeInOneStep, mergeWithinStep, close, revert, waitForChecks,
  };
};
