// The live GitHub scene of `make contract.live` (cf-ports task 10): a PR's whole life on code-factory-smoke, through the
// GitHub port wherever the port can reach it outside a workflow run: create a draft PR, find it by branch, read it
// (draft, no checks, conversation), mark it ready, comment, merge, then a revert PR through the pipeline's own
// `revertByGit` and its merge. The ready/comment/merge actions are driven with `gh` here because the port does them
// through `T3.pullRequests`, which exists only inside a workflow run (no probe workflow is deployed: a write into
// ~/.t3/workflows reloads and re-runs other runs' steps); the port is then asked what GitHub shows.
// The scene leaves the base branch as it found it: the revert PR is merged, and a failed attempt closes its PRs and
// deletes its branches (`cleanup`). Everything it adds lives under `contract/<stamp>.txt`.
import type { GhRun, GhRunner, GitHubPort, PrView } from "../../workflows/lib/ports/github.ts";

export type RevertByGit = (args: { project: string; baseRef: string; runId: string; prUrl: string; id: string; title: string }) => Promise<string>;

export type RoundTripDeps = {
  readonly gh: GhRunner;
  readonly github: GitHubPort;
  readonly revert: RevertByGit;
  // The local checkout of the smoke repo and its base branch.
  readonly project: string;
  readonly baseRef: string;
  // Makes the branch and file names of this attempt unique.
  readonly stamp: () => string;
  readonly log: (line: string) => void;
};

export type RoundTrip = { readonly run: () => Promise<void>; readonly cleanup: () => Promise<void> };

const short = (text: string): string => (text.length > 300 ? `…${text.slice(-300)}` : text).trim();

export const roundTrip = (deps: RoundTripDeps): RoundTrip => {
  let slug = "";
  let created: { prs: string[]; branches: string[] } = { prs: [], branches: [] };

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

  const run = async (): Promise<void> => {
    created = { prs: [], branches: [] };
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
    expect("a PR of a repo without CI has no checks", draft.checks.length === 0, draft.checks);

    await gh("ready", ["pr", "ready", url, "-R", slug]);
    const ready = await read("ready read", url);
    expect("a PR marked ready is open and not a draft", ready.state === "open" && !ready.isDraft, { state: ready.state, isDraft: ready.isDraft });

    await gh("comment", ["pr", "comment", url, "-R", slug, "--body", `comment of contract.live ${stamp}`]);
    const commented = await read("comment read", url);
    expect("the conversation comment is read back", commented.comments.some((c) => c.body.includes(`contract.live ${stamp}`) && c.path === null), commented.comments);

    await gh("merge", ["pr", "merge", url, "-R", slug, "--squash", "--delete-branch"]);
    const merged = await read("merge read", url);
    expect("a merged PR reads as merged with its merge commit", merged.state === "merged" && /^[0-9a-f]{40}$/.test(merged.mergeCommit ?? ""), { state: merged.state, mergeCommit: merged.mergeCommit });
    deps.log(`github: merged ${url} as ${merged.mergeCommit}`);

    const revertUrl = await deps.revert({ project: deps.project, baseRef: deps.baseRef, runId: `contract-live-${stamp}`, prUrl: url, id: `contract-live-${stamp}`, title });
    created.prs.push(revertUrl);
    created.branches.push(`cf/contract-live-${stamp}-revert`);
    deps.log(`github: revert PR ${revertUrl}`);
    const revertOpen = await read("revert read", revertUrl);
    expect("the revert PR is open and ready for review", revertOpen.state === "open" && !revertOpen.isDraft, { state: revertOpen.state, isDraft: revertOpen.isDraft });

    await gh("merge revert", ["pr", "merge", revertUrl, "-R", slug, "--squash", "--delete-branch"]);
    const reverted = await read("revert merged read", revertUrl);
    expect("the merged revert PR reads as merged", reverted.state === "merged", reverted.state);
    const left = await deps.gh(["api", `repos/${slug}/contents/${file}?ref=${deps.baseRef}`], deps.project);
    expect("after the revert the base branch does not hold the file", left.code !== 0, { file, code: left.code });
    deps.log(`github: reverted, ${file} is gone from ${deps.baseRef}`);
  };

  // Best effort: a PR that merged cannot be closed, a branch that is gone cannot be deleted; neither matters.
  const cleanup = async (): Promise<void> => {
    if (slug === "") return;
    for (const pr of created.prs) await deps.gh(["pr", "close", pr, "-R", slug], deps.project);
    for (const branch of created.branches) await deps.gh(["api", "-X", "DELETE", `repos/${slug}/git/refs/heads/${branch}`], deps.project);
  };

  return { run, cleanup };
};
