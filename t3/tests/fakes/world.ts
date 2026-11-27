// A fake of the outside world the pipeline touches besides the engine: a git remote, GitHub, the spend
// transcripts. It keeps what a scenario asserts on: which PRs exist and in what state, what was pushed, merged
// and cleaned up. Answers are scripted per call (the nth rebase, the nth verify, ...) and default to success.
import * as policy from "../../workflows/lib/policy.ts";
import { createRepoOps, type Exec } from "../../workflows/lib/repo-ops.ts";
import type {
  Check, GitHubOps, GitOps, Live, PrPoll, Pushed, RedCheck, Rebase, SpendReader,
} from "../../workflows/lib/pipeline.ts";
import type { PullRequestAction, PullRequestRef, PullRequestStanding } from "../../workflows/lib/ports/engine.ts";
import { BLOCK, type FakeClock, type PullRequestsFake } from "./engine.ts";
import { FakeGit } from "./git.ts";
import { FakeShell } from "./shell.ts";

export type FakePrState = "draft" | "open" | "merged" | "closed";
export type FakePr = {
  readonly url: string;
  readonly head: string;
  readonly title: string;
  readonly body: string;
  readonly isRevert: boolean;
  state: FakePrState;
  mergeMethod: string | null;
};

export const MERGE_SHA = "0123456789abcdef0123456789abcdef01234567";
const PASSING: PullRequestStanding = { state: "OPEN", checks: "passing" };
const MERGEABLE = '{"mergeable":"MERGEABLE","mergeStateStatus":"CLEAN","state":"OPEN"}';

// Answers per call, in order. After the list the default stands, unless the last item is a function: that one
// repeats ("always fails").
export type Scripted<A> = ReadonlyArray<A | (() => A)>;
const nth = <A>(list: Scripted<A> | undefined, call: number, fallback: A): A => {
  if (list === undefined) return fallback;
  const last = list[list.length - 1];
  const item = call < list.length ? list[call] : typeof last === "function" ? last : fallback;
  return typeof item === "function" ? (item as () => A)() : item;
};

// Calls beyond the script (and no repeating last item) go to `otherwise`.
const scripted = <A>(list: Scripted<A>, call: number, otherwise: () => Promise<A>): Promise<A> => {
  const last = list[list.length - 1];
  if (call >= list.length && typeof last !== "function") return otherwise();
  return Promise.resolve(nth(list, call, undefined as A));
};

export class FakeWorld {
  // Rebase, push, revert-by-git and cleanup run the real repo-ops code over this git; verify, e2e and the live test
  // (shell commands) and the `gh` reads stay scripted here until their ports exist.
  readonly fakeGit: FakeGit;
  private readonly exec: Exec = async (cmd, args) => {
    const flag = (name: string): string => args[args.indexOf(name) + 1] ?? "";
    if (cmd === "gh" && args[0] === "pr" && args[1] === "view" && args.includes("url")) {
      const pr = this.prs.find((p) => p.head === args[2]);
      return pr ? { code: 0, out: pr.url } : { code: 1, out: "no pull requests found" };
    }
    if (cmd === "gh" && args[0] === "pr" && args[1] === "view" && args.includes("mergeCommit")) return { code: 0, out: MERGE_SHA };
    if (cmd === "gh" && args[0] === "pr" && args[1] === "create") {
      if (this.isRevertByGitBroken) return { code: 1, out: "gh: could not create the pull request" };
      return { code: 0, out: this.newPr(flag("--head"), flag("--title"), flag("--body"), true, "open").url };
    }
    return { code: 1, out: `fake exec: unexpected ${cmd} ${args.join(" ")}` };
  };
  private readonly ops: ReturnType<typeof createRepoOps>;

  readonly prs: FakePr[] = [];
  readonly pushes: { readonly worktree: string; readonly branch: string }[] = [];
  readonly cleaned: { readonly runId: string; readonly branchPrefix: string | null }[] = [];
  readonly liveRuns: { readonly command: string; readonly timeoutMinutes: number }[] = [];
  readonly redCheckRuns: { readonly worktree: string; readonly testCommand: string | null }[] = [];
  readonly verifyRuns: { readonly worktree: string; readonly command: string }[] = [];
  readonly mergeAttempts: string[] = [];
  readonly feedbackReads: string[] = [];
  readonly pollsSince: string[] = [];
  // The next merges GitHub refuses, one message each; empty = merges succeed.
  refusals: string[] = [];
  // What `gh pr view --json mergeable,mergeStateStatus,state` returns after a refusal, per read.
  mergeStates: Scripted<string> = [MERGEABLE];
  // `pullRequests.act(pr, "revert")` works when true; when false it throws and the pipeline reverts by git.
  isRevertAvailable = true;
  // `git revert` and the PR from it fail, and GitHub's own revert PR never shows up.
  isRevertByGitBroken = false;
  isRevertPrListed = true;
  // The standing `pullRequests.wait(..., until checks)` returns for the kth wait of the run.
  standings: Scripted<PullRequestStanding | null | typeof BLOCK> = [PASSING];
  rebases: Scripted<Rebase> = [];
  verifies: Scripted<Check> = [];
  e2es: Scripted<Check> = [];
  // What each red check finds: by default one new test file that fails on the base.
  redChecks: Scripted<RedCheck> = [];
  lives: Scripted<Live> = [];
  polls: Scripted<PrPoll> = [];
  spent: { taskUsd: number; dayUsd: number } = { taskUsd: 0, dayUsd: 0 };
  private calls = { rebase: 0, verify: 0, e2e: 0, redCheck: 0, live: 0, poll: 0, mergeState: 0, standing: 0, commit: 0 };

  readonly clock: FakeClock;
  readonly repoUrl: string;

  constructor(clock: FakeClock, baseRef = "main", repoUrl = "https://github.com/acme/app") {
    this.clock = clock;
    this.repoUrl = repoUrl;
    this.fakeGit = FakeGit.forScenario(MERGE_SHA, baseRef);
    this.ops = createRepoOps({ policy, git: this.fakeGit, shell: new FakeShell(), exec: this.exec });
  }

  private newPr(head: string, title: string, body: string, isRevert: boolean, state: FakePrState): FakePr {
    const pr: FakePr = { url: `${this.repoUrl}/pull/${this.prs.length + 7}`, head, title, body, isRevert, state, mergeMethod: null };
    this.prs.push(pr);
    return pr;
  }
  private byUrl = (url: string): FakePr => {
    const pr = this.prs.find((p) => p.url === url);
    if (!pr) throw new Error(`fake github: no PR ${url}`);
    return pr;
  };

  nextCommit(): string {
    return (++this.calls.commit).toString(16).padStart(40, "0");
  }
  readonly merged = (): FakePr[] => this.prs.filter((p) => p.state === "merged" && !p.isRevert);
  readonly reverts = (): FakePr[] => this.prs.filter((p) => p.isRevert);

  readonly git: GitOps = {
    rebase: (worktree, baseRef) => scripted(this.rebases, this.calls.rebase++, () => this.ops.git.rebase(worktree, baseRef)),
    verify: async (worktree, _baseRef, command) => {
      this.verifyRuns.push({ worktree, command });
      return nth(this.verifies, this.calls.verify++, { ok: true, reason: "verify passed", head: "head0", tail: "" });
    },
    e2e: async () => nth(this.e2es, this.calls.e2e++, { ok: true, reason: "e2e passed", head: "head0", tail: "" }),
    redCheck: async ({ worktree, testCommand }) => {
      this.redCheckRuns.push({ worktree, testCommand });
      return nth(this.redChecks, this.calls.redCheck++, { files: [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "fails" }] });
    },
    push: async (worktree, branch): Promise<Pushed> => {
      this.pushes.push({ worktree, branch });
      return this.ops.git.push(worktree, branch);
    },
    live: async ({ command, timeoutMinutes }) => {
      this.liveRuns.push({ command, timeoutMinutes });
      return nth(this.lives, this.calls.live++, { ok: true, head: "livehead", tail: "live ok" });
    },
    revertByGit: (args) => this.ops.git.revertByGit(args),
    cleanup: async (args) => {
      this.cleaned.push({ runId: args.runId, branchPrefix: args.branchPrefix });
      await this.ops.git.cleanup(args);
    },
  };

  readonly github: GitHubOps = {
    feedback: async (_project, prUrl) => {
      this.feedbackReads.push(prUrl);
      return "(no comments)";
    },
    poll: async (_project, _prUrl, since) => {
      this.pollsSince.push(since);
      return nth(this.polls, this.calls.poll++, { state: "open", changesRequested: null });
    },
    failingChecks: async () => "- ci / build: failing",
    field: async (_project, prUrl, field) => {
      const pr = this.byUrl(prUrl);
      if (field === "isDraft") return pr.state === "draft" ? "true" : "false";
      if (field === "state") return pr.state === "merged" ? "MERGED" : pr.state === "closed" ? "CLOSED" : "OPEN";
      return MERGE_SHA;
    },
    mergeState: async () => nth(this.mergeStates, this.calls.mergeState++, MERGEABLE),
    findRevertPr: async (_project, prUrl) => !this.isRevertPrListed ? null : this.prs.find((p) => p.isRevert && p.body.includes(prUrl))?.url ?? null,
    existingPr: async (_cwd, branch) => this.prs.find((p) => p.head === branch)?.url ?? null,
    createDraftPr: async ({ head, title, body }) => this.newPr(head, title, body, false, "draft").url,
  };

  readonly spend: SpendReader = {
    read: async () => ({ ...this.spent, timeZone: "Asia/Singapore", unknownModels: [] }),
  };

  readonly pullRequests: PullRequestsFake = {
    act: async (ref: PullRequestRef, action: PullRequestAction, options) => {
      const pr = this.byUrl(ref.url);
      if (action === "ready") {
        if (pr.state !== "draft") throw new Error("Pull request is not a draft");
        pr.state = "open";
      } else if (action === "merge") {
        this.mergeAttempts.push(pr.url);
        if (pr.state === "merged") throw new Error("Pull request is already merged");
        const refusal = this.refusals.shift();
        if (refusal !== undefined) throw new Error(refusal);
        pr.state = "merged";
        pr.mergeMethod = options?.mergeMethod ?? null;
      } else if (action === "close") {
        pr.state = "closed";
      } else if (action === "revert") {
        if (!this.isRevertAvailable) throw new Error("revert is not available");
        this.newPr(`revert-${pr.head}`, `Revert "${pr.title}"`, `Reverts ${pr.url}`, true, "open");
      }
    },
    standing: () => nth(this.standings, this.calls.standing++, PASSING),
  };
}
