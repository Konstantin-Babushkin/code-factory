// A fake of the GitHub port (cf-ports task 6): pull requests in memory with the state GitHub keeps for them (draft, merged,
// mergeability, checks, reviews, comments). A scenario scripts what GitHub answers (checks standings, polls, merge
// refusals and the mergeability that follows) and reads what happened (which PRs exist and in what state, which merges
// were tried). The contract suite (tests/contract/github.contract.ts) runs on this fake and on the real adapter.
import * as policy from "../../workflows/lib/policy.ts";
import type {
  CloseResult, CreatePrArgs, CreatePrResult, FindPrResult, GitHubPort, JournaledMerge, MergeRefusal, MergeResult, Mergeability, MergeStatus,
  MergeWithinStepResult, PrCheck, PrComment, PrReview, PrState, PrView, ReadChecksResult, ReadPrResult, ReadyResult, RevertResult,
  DispatchResult, MergeMessageResult, ReadChangeResult, WorkflowRunInfo, WorkflowRunsResult,
} from "../../workflows/lib/ports/github.ts";
import type { Engine, Flow, PullRequestEffects, PullRequestRef, PullRequestStanding, Sch } from "../../workflows/lib/ports/engine.ts";
import { BLOCK, type ChecksScript, type FakeClock } from "./engine.ts";

export type FakePrState = "draft" | "open" | "merged" | "closed";
export type FakePr = {
  readonly url: string;
  head: string;
  readonly title: string;
  readonly body: string;
  readonly isRevert: boolean;
  state: FakePrState;
  mergeMethod: string | null;
  mergeability: Mergeability;
  mergeStatus: MergeStatus;
  mergeCommit: string | null;
  checks: ReadonlyArray<PrCheck>;
  reviews: ReadonlyArray<PrReview>;
  comments: ReadonlyArray<PrComment>;
};

export const MERGE_SHA = "0123456789abcdef0123456789abcdef01234567";
const PASSING: PullRequestStanding = { state: "OPEN", checks: "passing" };
export type MergeStateSeed = { readonly state?: PrState; readonly mergeability: Mergeability; readonly mergeStatus: MergeStatus };
export const MERGEABLE: MergeStateSeed = { mergeability: "mergeable", mergeStatus: "clean" };
const DEFAULT_CHECKS: ReadonlyArray<PrCheck> = [{ name: "ci / build", state: "failing", link: "https://ci.example/build" }];
const POLL_REVIEW_DELAY_MS = 60_000;
// The fake engine ignores result schemas.
const NO_SCHEMA = {};

// Answers per call, in order. After the list the default stands, unless the last item is a function: that one
// repeats ("always fails").
export type Scripted<A> = ReadonlyArray<A | (() => A)>;
export const nth = <A>(list: Scripted<A> | undefined, call: number, fallback: A): A => {
  if (list === undefined) return fallback;
  const last = list[list.length - 1];
  const item = call < list.length ? list[call] : typeof last === "function" ? last : fallback;
  return typeof item === "function" ? (item as () => A)() : item;
};

export type PollSeed = { readonly state: string; readonly changesRequested: string | null };

const viewState = (state: FakePrState): PrState => (state === "draft" ? "open" : state);

export class FakeGitHub implements GitHubPort, ChecksScript {
  readonly prs: FakePr[] = [];
  // Each merge GitHub gets, refused or not, and each action done through T3.pullRequests.
  readonly mergeAttempts: string[] = [];
  readonly acts: string[] = [];
  readonly pollsSince: string[] = [];
  // The next merges GitHub refuses, one message each; empty = merges succeed.
  refusals: string[] = [];
  // The mergeability the PR has after each refusal, per refusal; null = the PR keeps the state it has.
  mergeStates: Scripted<MergeStateSeed> | null = null;
  // What each poll (a read with `since`) finds: the PR turns out merged or closed, or a review asks for changes.
  polls: Scripted<PollSeed> = [];
  // The standing `pullRequests.wait(..., until checks)` returns for the kth wait of the run.
  standings: Scripted<PullRequestStanding | null | typeof BLOCK> = [PASSING];
  // `pullRequests.act(pr, "revert")` works when true; when false it throws and the pipeline reverts by git.
  isRevertAvailable = true;
  // The PR from `git revert` cannot be created, and GitHub's own revert PR never shows up.
  isRevertByGitBroken = false;
  isRevertPrListed = true;
  // The next createPr fails with this message / creates the PR at this URL (the contract's scenes).
  // The comments a PR has from the start, for every PR the pipeline creates.
  commentsOnNewPrs: ReadonlyArray<PrComment> = [];
  // GitHub cannot say whether a branch has a PR (not "no PR": it does not answer).
  lookupFailure: string | null = null;
  createFailure: string | null = null;
  nextCreatedUrl: string | null = null;

  // `cf merge-batch` (L82): the files each PR changes (by URL), every merge with a message, the next such merges GitHub refuses, the
  // workflows dispatched (`<file>@<ref>`), the next dispatches that fail, and the run lists `gh run list` answers per workflow file.
  readonly changedFiles = new Map<string, ReadonlyArray<string>>();
  readonly messageMerges: { readonly url: string; readonly method: string; readonly subject: string; readonly body: string }[] = [];
  messageRefusals: string[] = [];
  readonly dispatches: string[] = [];
  dispatchFailures: string[] = [];
  readonly workflowRuns = new Map<string, Scripted<ReadonlyArray<WorkflowRunInfo>>>();
  baseRef = "main";

  private calls = { mergeState: 0, standing: 0, poll: 0 };
  private readonly runListCalls = new Map<string, number>();
  private checksWait: Pick<PullRequestEffects, "waitForChecks"> | null = null;
  private steps: Pick<Engine, "step" | "stepTry" | "attempt" | "promise"> | null = null;
  private readonly clock: FakeClock;
  private readonly repoUrl: string;

  constructor(clock: FakeClock, repoUrl = "https://github.com/acme/app") {
    this.clock = clock;
    this.repoUrl = repoUrl;
  }

  // The engine whose journaled steps `merge` and `revert` run in, and whose checks wait `waitForChecks` goes through.
  attach(engine: Pick<Engine, "step" | "stepTry" | "attempt" | "promise">, checksWait: Pick<PullRequestEffects, "waitForChecks">): void {
    this.steps = engine;
    this.checksWait = checksWait;
  }

  newPr(head: string, title: string, body: string, isRevert: boolean, state: FakePrState): FakePr {
    const pr: FakePr = {
      url: `${this.repoUrl}/pull/${this.prs.length + 7}`, head, title, body, isRevert, state, mergeMethod: null,
      mergeability: "mergeable", mergeStatus: "clean", mergeCommit: null, checks: DEFAULT_CHECKS, reviews: [], comments: [],
    };
    this.prs.push(pr);
    return pr;
  }
  // A PR exactly as GitHub shows it, with its checks (none when not given; the contract's scenes).
  seed(view: PrView & { readonly checks?: ReadonlyArray<PrCheck> }, head = "feature"): FakePr {
    const pr = this.newPr(head, "seeded", "", false, view.isDraft && view.state === "open" ? "draft" : view.state);
    const seeded: FakePr = { ...pr, url: view.url, mergeability: view.mergeability, mergeStatus: view.mergeStatus,
      mergeCommit: view.mergeCommit, checks: view.checks ?? [], reviews: view.reviews, comments: view.comments };
    this.prs[this.prs.length - 1] = seeded;
    return seeded;
  }
  // GitHub's own revert PR of `prUrl`, as listed (the contract's scenes).
  // `body` says which PR it reverts; with no body GitHub's revert PR is found by its title only.
  seedRevertPr(url: string, title: string, body: string): void {
    this.prs.push({ ...this.newPr("revert", title, body, true, "open"), url });
    this.prs.splice(this.prs.length - 2, 1);
  }
  readonly merged = (): FakePr[] => this.prs.filter((p) => p.state === "merged" && !p.isRevert);
  readonly reverts = (): FakePr[] => this.prs.filter((p) => p.isRevert);
  private byUrl = (url: string): FakePr | undefined => this.prs.find((p) => p.url === url);

  // A checks wait that finds the PR merged: GitHub has merged it, with its merge commit.
  standing(_name?: string, ref?: PullRequestRef): PullRequestStanding | null | typeof BLOCK {
    const found = nth(this.standings, this.calls.standing++, PASSING);
    const pr = found !== null && found !== BLOCK && found.state === "MERGED" && ref !== undefined ? this.byUrl(ref.url) : undefined;
    if (pr !== undefined) this.markMerged(pr);
    return found;
  }

  // The next polls (reads with `since`) fail with these reasons, in order (a scenario's seam).
  pollFailures: string[] = [];

  // GitHub shows no merge commit for the merged PRs (a scenario's seam).
  noMergeCommit = false;
  // The next reads of a merged PR show no merge commit yet (GitHub sets it a moment after the merge returns).
  hiddenMergeCommitReads = 0;

  // Called when a PR becomes merged (a scenario's seam).
  afterMerge: (() => void) | null = null;

  private markMerged(pr: FakePr): void {
    this.afterMerge?.();
    pr.state = "merged";
    pr.mergeCommit = this.noMergeCommit ? null : MERGE_SHA;
  }

  private viewOf(pr: FakePr, since: string | undefined): PrView {
    const isNew = (at: string): boolean => since === undefined || at > since;
    return {
      url: pr.url, state: viewState(pr.state), isDraft: pr.state === "draft", mergeability: pr.mergeability,
      mergeStatus: pr.mergeStatus, mergeCommit: pr.mergeCommit,
      reviews: pr.reviews.filter((r) => isNew(r.submittedAt)), comments: pr.comments.filter((c) => isNew(c.createdAt)),
    };
  }

  private applyPoll(pr: FakePr, seed: PollSeed): void {
    if (seed.state === "merged") this.markMerged(pr);
    if (seed.state === "closed") pr.state = seed.state;
    if (seed.changesRequested === null) return;
    const at = seed.changesRequested.indexOf(": ");
    pr.reviews = [...pr.reviews, {
      state: "changes-requested",
      author: at < 0 ? "" : seed.changesRequested.slice(0, at),
      body: at < 0 ? seed.changesRequested : seed.changesRequested.slice(at + 2),
      submittedAt: new Date(this.clock.now() + POLL_REVIEW_DELAY_MS).toISOString(),
    }];
  }

  async createPr(a: CreatePrArgs): Promise<CreatePrResult> {
    if (this.createFailure !== null) return { kind: "failed", reason: `gh pr create failed (exit 1): ${this.createFailure}` };
    if (!a.isDraft && this.isRevertByGitBroken) return { kind: "failed", reason: "gh pr create failed (exit 1): could not create the pull request" };
    const pr = this.newPr(a.head, a.title, a.body, !a.isDraft, a.isDraft ? "draft" : "open");
    pr.comments = this.commentsOnNewPrs;
    if (this.nextCreatedUrl === null) return { kind: "created", url: pr.url };
    const index = this.prs.indexOf(pr);
    this.prs[index] = { ...pr, url: this.nextCreatedUrl };
    return { kind: "created", url: this.nextCreatedUrl };
  }

  async findPrForBranch(_cwd: string, branch: string): Promise<FindPrResult> {
    if (this.lookupFailure !== null) return { kind: "failed", reason: `gh pr view failed (exit 1): ${this.lookupFailure}` };
    const pr = this.prs.find((p) => p.head === branch);
    return pr ? { kind: "found", url: pr.url } : { kind: "not-found" };
  }

  async readPr(ref: PullRequestRef, options: { readonly since?: string } = {}): Promise<ReadPrResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    if (options.since !== undefined) {
      this.pollsSince.push(options.since);
      const failure = this.pollFailures.shift();
      if (failure !== undefined) return { kind: "failed", reason: failure };
      const seed = nth<PollSeed>(this.polls, this.calls.poll++, { state: "open", changesRequested: null });
      this.applyPoll(pr, seed);
    }
    const view = this.viewOf(pr, options.since);
    if (pr.state === "merged" && this.hiddenMergeCommitReads > 0) {
      this.hiddenMergeCommitReads--;
      return { kind: "read", pr: { ...view, mergeCommit: null } };
    }
    return { kind: "read", pr: view };
  }

  async readChecks(ref: PullRequestRef): Promise<ReadChecksResult> {
    const pr = this.byUrl(ref.url);
    return pr ? { kind: "read", checks: pr.checks } : { kind: "not-found" };
  }

  async findRevertPr(ref: PullRequestRef, prTitle: string): Promise<FindPrResult> {
    const reverts = this.isRevertPrListed ? this.prs.filter((p) => p.isRevert) : [];
    const url = (reverts.find((p) => p.body.includes(ref.url)) ?? reverts.find((p) => p.title.startsWith("Revert") && p.title.includes(prTitle)))?.url;
    return url === undefined ? { kind: "not-found" } : { kind: "found", url };
  }

  async explainMergeRefusal(ref: PullRequestRef, refusal: string): Promise<MergeRefusal> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    const outcome = policy.mergeOutcomeOf({ state: viewState(pr.state), mergeability: pr.mergeability, mergeStatus: pr.mergeStatus }, refusal);
    return outcome === "other" ? { kind: "failed", reason: `merge refused: ${refusal}` } : { kind: outcome };
  }

  async readChange(ref: PullRequestRef): Promise<ReadChangeResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    return {
      kind: "read",
      change: {
        number: Number(pr.url.split("/").pop()), title: pr.title, body: pr.body, state: viewState(pr.state), isDraft: pr.state === "draft",
        baseRef: this.baseRef, headRef: pr.head, files: this.changedFiles.get(pr.url) ?? [],
      },
    };
  }

  async mergeWithMessage(ref: PullRequestRef, method: "squash" | "merge", message: { readonly subject: string; readonly body: string }): Promise<MergeMessageResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "refused", reason: "no such pull request" };
    this.messageMerges.push({ url: pr.url, method, ...message });
    const refusal = this.messageRefusals.shift();
    if (refusal !== undefined) return { kind: "refused", reason: refusal };
    this.afterMerge?.();
    pr.state = "merged";
    pr.mergeCommit = `${MERGE_SHA.slice(0, -2)}${String(this.messageMerges.length).padStart(2, "0")}`;
    return { kind: "merged" };
  }

  async dispatchWorkflow(_project: string, file: string, ref: string): Promise<DispatchResult> {
    const failure = this.dispatchFailures.shift();
    if (failure !== undefined) return { kind: "failed", reason: failure };
    this.dispatches.push(`${file}@${ref}`);
    return { kind: "dispatched" };
  }

  async listWorkflowRuns(_project: string, file: string): Promise<WorkflowRunsResult> {
    const call = this.runListCalls.get(file) ?? 0;
    this.runListCalls.set(file, call + 1);
    return { kind: "read", runs: nth(this.workflowRuns.get(file), call, []) };
  }

  *markReady(ref: PullRequestRef): Flow<ReadyResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    if (pr.state === "draft") {
      this.acts.push(`ready ${pr.url}`);
      pr.state = "open";
    }
    return { kind: "ready" };
  }

  // The merge itself; GitHub's refusal fails an effect, as T3's `act` fails (a try/catch around this flow does not catch it).
  *mergeWithinStep(ref: PullRequestRef, mergeMethod: string): Flow<MergeWithinStepResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    if (pr.state === "merged") return { kind: "merged" };
    this.mergeAttempts.push(pr.url);
    this.acts.push(`merge ${pr.url} ${mergeMethod}`);
    const refusal = this.refusals.shift();
    if (refusal !== undefined) {
      if (this.mergeStates !== null) {
        const after = nth(this.mergeStates, this.calls.mergeState++, MERGEABLE);
        pr.mergeability = after.mergeability;
        pr.mergeStatus = after.mergeStatus;
        if (after.state !== undefined && after.state !== "open") pr.state = after.state;
      }
      return yield* this.engine().promise((): Promise<never> => Promise.reject(new Error(refusal)));
    }
    this.afterMerge?.();
    pr.state = "merged";
    pr.mergeMethod = mergeMethod;
    pr.mergeCommit = MERGE_SHA;
    return { kind: "merged" };
  }

  *mergeInOneStep(ref: PullRequestRef, mergeMethod: string, step: string): Flow<MergeResult> {
    const engine = this.engine();
    const verdict = yield* engine.step(step, NO_SCHEMA as Sch<JournaledMerge>, function* (this: FakeGitHub) {
      const tried = yield* engine.attempt(() => this.attempt(ref, mergeMethod));
      if (tried.outcome === "done") return { kind: "merged", reason: "" } as const;
      const explained = policy.mergeVerdictText(yield* engine.promise(() => this.explainMergeRefusal(ref, tried.reason)));
      return { kind: explained === "other" ? "failed" : explained, reason: tried.reason } as const;
    }.bind(this));
    return verdict.kind === "merged" ? { kind: "merged" } : { kind: verdict.kind, reason: verdict.reason };
  }

  private *attempt(ref: PullRequestRef, mergeMethod: string): Flow<void> {
    const merged = yield* this.mergeWithinStep(ref, mergeMethod);
    if (merged.kind !== "merged") throw new Error(policy.prFailureText(merged));
  }

  private engine(): Pick<Engine, "step" | "stepTry" | "attempt" | "promise"> {
    if (this.steps === null) throw new Error("fake github: attach an engine before a merge or a revert");
    return this.steps;
  }

  *close(ref: PullRequestRef): Flow<CloseResult> {
    const pr = this.byUrl(ref.url);
    if (!pr) return { kind: "not-found" };
    if (pr.state === "closed") return { kind: "closed" };
    this.acts.push(`close ${pr.url}`);
    pr.state = "closed";
    return { kind: "closed" };
  }

  *revert(ref: PullRequestRef, step: string): Flow<RevertResult> {
    const tried = yield* this.engine().stepTry(step, NO_SCHEMA as Sch<void>, () => this.askRevert(ref));
    return tried.outcome === "done" ? { kind: "requested" } : { kind: "failed", reason: tried.reason };
  }

  private *askRevert(ref: PullRequestRef): Flow<void> {
    const pr = this.byUrl(ref.url);
    if (!pr) throw new Error(`fake github: no PR ${ref.url}`);
    this.acts.push(`revert ${pr.url}`);
    if (!this.isRevertAvailable) throw new Error("revert is not available");
    this.newPr(`revert-${pr.head}`, `Revert "${pr.title}"`, `Reverts ${pr.url}`, true, "open");
  }

  *waitForChecks(name: string, ref: PullRequestRef, timeout: string): Flow<PullRequestStanding | null> {
    if (this.checksWait === null) throw new Error("fake github: attach an engine before a checks wait");
    return yield* this.checksWait.waitForChecks(name, ref, timeout);
  }
}
