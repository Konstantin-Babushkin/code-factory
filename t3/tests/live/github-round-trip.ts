// The live GitHub scene of `make contract.live` (cf-ports task 10): a PR's whole life on code-factory-smoke, through the
// GitHub port wherever the port can reach it outside a workflow run: create a draft PR, find it by branch, read it
// (draft, no checks, conversation), mark it ready, comment, merge, wait for its checks, a second merge GitHub refuses (caught inside a step), then a revert PR through the
// pipeline's own `revertByGit` and its merge. Ready, merge and the checks wait (of the merged PR: it answers at once) go through `T3.pullRequests` (`wait` and
// `act`), which exists only inside a workflow run: `pr` runs them in a probe workflow on a throwaway second T3 server
// (pr-effects-probe.ts; a write into ~/.t3/workflows would re-run other runs' steps). The comment and the revert PR's merge
// are driven with `gh`; the port is then asked what GitHub shows.
// The scene leaves the base branch as it found it: the revert PR is merged, and a failed attempt closes its PRs and
// deletes its branches (`cleanup`); one that failed after the first PR merged finishes the revert first (a revert PR
// merged), so the base branch never keeps `contract/<stamp>.txt`. Everything it adds lives under that path.
import type { PrActs } from "./pr-effects-probe.ts";
import type { GhRun, GhRunner, GitHubPort, PrView } from "../../workflows/lib/ports/github.ts";

export type RevertByGit = (args: { project: string; baseRef: string; runId: string; prUrl: string; id: string; title: string }) => Promise<string>;

export type RoundTripDeps = {
  readonly gh: GhRunner;
  readonly github: GitHubPort;
  readonly revert: RevertByGit;
  readonly pr: PrActs;
  // The local checkout of the smoke repo and its base branch.
  readonly project: string;
  readonly baseRef: string;
  // Makes the branch and file names of this attempt unique.
  readonly stamp: () => string;
  readonly log: (line: string) => void;
};

export type RoundTrip = { readonly run: () => Promise<void>; readonly cleanup: () => Promise<void> };

const MERGE_METHOD = "squash";

const short = (text: string): string => (text.length > 300 ? `…${text.slice(-300)}` : text).trim();

export const roundTrip = (deps: RoundTripDeps): RoundTrip => {
  let slug = "";
  let created: { prs: string[]; branches: string[] } = { prs: [], branches: [] };
  // Set before the merge is tried: whether it landed is read from the base branch, not assumed.
  let mergeTried: { url: string; title: string; file: string; stamp: string } | null = null;
  let revertUrl: string | null = null;

  const gh = async (what: string, args: ReadonlyArray<string>): Promise<string> => {
    const run: GhRun = await deps.gh(args, deps.project);
    if (run.code !== 0) throw new Error(`${what}: gh ${args.join(" ")} exit ${run.code}: ${short(`${run.stderr}${run.stdout}`)}`);
    return run.stdout.trim();
  };
  const ref = (url: string) => ({ project: deps.project, url });
  const read = async (what: string, url: string): Promise<PrView> => {
    const got = await deps.github.readPr(ref(url));
    if (got.kind !== "read") throw new Error(`${what}: the port could not read ${url}: ${JSON.stringify(got)}`);
    return got.pr;
  };
  const expect = (what: string, ok: boolean, shown: unknown): void => {
    if (!ok) throw new Error(`${what}: ${JSON.stringify(shown)}`);
  };

  // `revertByGit` finds the PR of its branch when there is one, so a second call after a failed one does not open another.
  const openRevert = async (merged: { url: string; title: string; stamp: string }): Promise<string> => {
    const url = await deps.revert({
      project: deps.project, baseRef: deps.baseRef, runId: `contract-live-${merged.stamp}`, prUrl: merged.url, id: `contract-live-${merged.stamp}`, title: merged.title,
    });
    created.prs.push(url);
    created.branches.push(`cf/contract-live-${merged.stamp}-revert`);
    deps.log(`github: revert PR ${url}`);
    return url;
  };
  const isOnBase = async (file: string): Promise<boolean> => (await deps.gh(["api", `repos/${slug}/contents/${file}?ref=${deps.baseRef}`], deps.project)).code === 0;

  const run = async (): Promise<void> => {
    created = { prs: [], branches: [] };
    mergeTried = null;
    revertUrl = null;
    const stamp = deps.stamp();
    const branch = `contract-live/${stamp}`;
    const file = `contract/${stamp}.txt`;
    slug = await gh("repo", ["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]);
    const baseSha = await gh("base sha", ["api", `repos/${slug}/git/ref/heads/${deps.baseRef}`, "-q", ".object.sha"]);
    await gh("branch", ["api", `repos/${slug}/git/refs`, "-X", "POST", "-f", `ref=refs/heads/${branch}`, "-f", `sha=${baseSha}`]);
    created.branches.push(branch);
    await gh("file", ["api", `repos/${slug}/contents/${file}`, "-X", "PUT", "-f", `message=test: contract.live ${stamp}`,
      "-f", `content=${Buffer.from(`contract.live ${stamp}\n`).toString("base64")}`, "-f", `branch=${branch}`]);

    const title = `[TEST] contract.live ${stamp}`;
    const made = await deps.github.createPr({ cwd: deps.project, base: deps.baseRef, head: branch, title, body: "Opened and reverted by `make contract.live`; safe to ignore.", isDraft: true });
    if (made.kind !== "created") throw new Error(`createPr: ${made.reason}`);
    const url = made.url;
    created.prs.push(url);
    deps.log(`github: created draft PR ${url}`);

    const found = await deps.github.findPrForBranch(deps.project, branch);
    expect("findPrForBranch gave another PR", found.kind === "found" && found.url === url, found);

    const draft = await read("draft read", url);
    expect("a new draft PR reads as open and draft", draft.state === "open" && draft.isDraft, { state: draft.state, isDraft: draft.isDraft });
    const checks = await deps.github.readChecks(ref(url));
    expect("a PR of a repo without CI has no checks", checks.kind === "read" && checks.checks.length === 0, checks);

    await deps.pr.ready(url);
    const ready = await read("ready read", url);
    expect("a PR marked ready is open and not a draft", ready.state === "open" && !ready.isDraft, { state: ready.state, isDraft: ready.isDraft });

    await gh("comment", ["pr", "comment", url, "-R", slug, "--body", `comment of contract.live ${stamp}`]);
    const commented = await read("comment read", url);
    expect("the conversation comment is read back", commented.comments.some((c) => c.body.includes(`contract.live ${stamp}`) && c.path === null), commented.comments);

    mergeTried = { url, title, file, stamp };
    await deps.pr.merge(url, MERGE_METHOD);
    await deps.gh(["api", "-X", "DELETE", `repos/${slug}/git/refs/heads/${branch}`], deps.project);
    const merged = await read("merge read", url);
    expect("a merged PR reads as merged with its merge commit", merged.state === "merged" && /^[0-9a-f]{40}$/.test(merged.mergeCommit ?? ""), { state: merged.state, mergeCommit: merged.mergeCommit });
    deps.log(`github: merged ${url} as ${merged.mergeCommit}`);
    // A merge ends any wait, so this one answers at once: an open PR without CI never settles `until: "checks"` and would only time out.
    const standing = await deps.pr.checks(url);
    expect("T3 stands a merged PR without CI merged with no checks", standing.state === "merged" && standing.checks === "none", standing);

    // GitHub refuses a second merge of the same PR: the real T3 hands that refusal to the step's `attempt` as a value.
    const refusal = await deps.pr.refusedMerge(url, MERGE_METHOD);
    deps.log(`github: a second merge of ${url} is refused inside a step: ${short(refusal)}`);

    revertUrl = await openRevert(mergeTried);
    const revertOpen = await read("revert read", revertUrl);
    expect("the revert PR is open and ready for review", revertOpen.state === "open" && !revertOpen.isDraft, { state: revertOpen.state, isDraft: revertOpen.isDraft });

    await gh("merge revert", ["pr", "merge", revertUrl, "-R", slug, "--squash", "--delete-branch"]);
    const reverted = await read("revert merged read", revertUrl);
    expect("the merged revert PR reads as merged", reverted.state === "merged", reverted.state);
    const left = await deps.gh(["api", `repos/${slug}/contents/${file}?ref=${deps.baseRef}`], deps.project);
    expect("after the revert the base branch does not hold the file", left.code !== 0, { file, code: left.code });
    deps.log(`github: reverted, ${file} is gone from ${deps.baseRef}`);
  };

  // First finish what the attempt left on the base branch (the merged PR's file: revert it and merge the revert), then,
  // best effort, close what is still open and delete the branches: a PR that merged cannot be closed, a branch that is gone cannot
  // be deleted. A failed revert is thrown after the tidying, so the runner prints it.
  const cleanup = async (): Promise<void> => {
    if (slug === "") return;
    let failure: unknown = null;
    try {
      if (mergeTried !== null && (await isOnBase(mergeTried.file))) {
        revertUrl ??= await openRevert(mergeTried);
        await gh("merge revert", ["pr", "merge", revertUrl, "-R", slug, "--squash", "--delete-branch"]);
        if (await isOnBase(mergeTried.file)) throw new Error(`cleanup: ${mergeTried.file} is still on ${deps.baseRef} after merging ${revertUrl}`);
        deps.log(`github: cleanup reverted ${mergeTried.file} with ${revertUrl}`);
      }
    } catch (error) {
      failure = error;
    }
    for (const pr of created.prs) await deps.gh(["pr", "close", pr, "-R", slug], deps.project);
    for (const branch of created.branches) await deps.gh(["api", "-X", "DELETE", `repos/${slug}/git/refs/heads/${branch}`], deps.project);
    if (failure !== null) throw failure;
  };

  return { run, cleanup };
};
