// The contract of the GitHub port (cf-ports 4a.3): one suite, run on the fake and on the real adapter over recorded `gh`
// output (t3/tests/github-contract.test.ts). A scene is a PR as GitHub showed it: the real adapter reads it from the
// recording named in `files`, the fake is seeded from `seed`; both must give the same answers. What the pipeline may
// rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { GitHubPort, PrCheck, PrComment, PrReview, PrView } from "../../workflows/lib/ports/github.ts";
import type { Flow, PullRequestRef, PullRequestStanding } from "../../workflows/lib/ports/engine.ts";
import { driveFlow } from "../fakes/engine.ts";
import type { GhScene } from "../fakes/gh-fixtures.ts";

// A PR as the contract seeds it: what readPr reports, plus what readChecks reports.
export type SeedPr = PrView & { readonly checks: ReadonlyArray<PrCheck> };

export type Scene = {
  readonly name: string;
  readonly files: GhScene;
  // The PR as the port reports it. A number as a body stands for a long text of that length (only its length is compared).
  readonly seed: SeedPr;
  readonly hasExactBodies: boolean;
};

export type GitHubWorld = {
  readonly scenes: ReadonlyArray<Scene>;
  // branch name -> PR url
  readonly branches?: Readonly<Record<string, string>>;
  // GitHub opens a revert PR as `revertUrl`: its body says `Reverts <prUrl>` (by "body"), or only its title names the
  // reverted PR (by "title", GitHub's own wording `Revert "<title>"`).
  readonly revert?: { readonly prUrl: string; readonly revertUrl: string; readonly title: string; readonly by: "body" | "title" };
  // The next revert request is refused.
  readonly revertRefused?: boolean;
  // `createPr` answers this; null = creates the PR at `createdUrl`.
  readonly createFailure?: string;
  readonly createdUrl?: string;
  // The next merge is refused with this message.
  readonly refuseMerge?: string;
  readonly standing?: PullRequestStanding | null;
};

export type GitHubSubject = {
  readonly name: string;
  // `acts` are the actions done through T3.pullRequests: `ready <url>`, `merge <url> <method>`, `close <url>`, `revert <url>`.
  readonly make: (world: GitHubWorld) => { readonly port: GitHubPort; readonly acts: () => ReadonlyArray<string> };
};

const REPO = "https://github.com/Konstantin-Babushkin/code-factory";
const SMOKE = "https://github.com/Konstantin-Babushkin/code-factory-smoke";
const CLI = "https://github.com/cli/cli";

const review = (state: PrReview["state"], author: string, submittedAt: string, body: string | number): PrReview =>
  ({ state, author, submittedAt, body: typeof body === "number" ? "x".repeat(body) : body });
const comment = (author: string, createdAt: string, body: string | number, path: string | null = null, line: number | null = null): PrComment =>
  ({ author, createdAt, body: typeof body === "number" ? "x".repeat(body) : body, path, line });
const checks = (counts: { passing: number; skipped: number }, failing: ReadonlyArray<{ name: string; link: string }>): ReadonlyArray<PrCheck> => [
  ...Array.from({ length: counts.passing }, (_, i): PrCheck => ({ name: `passing ${i}`, state: "passing", link: `https://ci.example/p${i}` })),
  ...Array.from({ length: counts.skipped }, (_, i): PrCheck => ({ name: `skipped ${i}`, state: "skipped", link: `https://ci.example/s${i}` })),
  ...failing.map((f): PrCheck => ({ ...f, state: "failing" })),
];
const view = (v: Omit<SeedPr, "checks" | "reviews" | "comments"> & Partial<Pick<SeedPr, "checks" | "reviews" | "comments">>): SeedPr =>
  ({ checks: [], reviews: [], comments: [], ...v });

const FAILING_CHECK = { name: "fail", link: "https://github.com/Konstantin-Babushkin/code-factory-smoke/actions/runs/45964581207/job/140390101460" };

export const SCENES = {
  merged: {
    name: "merged",
    files: { url: `${REPO}/pull/108`, view: "view-merged.json", checks: null, inline: "inline-comments-none.json" },
    seed: view({ url: `${REPO}/pull/108`, state: "merged", isDraft: false, mergeability: "unknown", mergeStatus: "unknown", mergeCommit: "04eda7629076e0ed69387d648a42b73078ad7881" }),
    hasExactBodies: true,
  },
  closedWithComment: {
    name: "closed with a comment",
    files: { url: `${REPO}/pull/87`, view: "view-closed-with-comment.json", checks: null, inline: "inline-comments-none.json" },
    seed: view({
      url: `${REPO}/pull/87`, state: "closed", isDraft: false, mergeability: "unknown", mergeStatus: "unknown", mergeCommit: null,
      comments: [comment("Konstantin-Babushkin", "2026-11-26T22:47:55Z",
        "Closed unmerged by the night operator with the operator's OK: the live test failed on a live-check harness bug (fixed in #81/#88), not on the change; a manual live check on that commit passed.")],
    }),
    hasExactBodies: true,
  },
  draft: {
    name: "draft",
    files: { url: `${SMOKE}/pull/3`, view: "view-draft-clean.json", checks: null, inline: "inline-comments-none.json" },
    seed: view({ url: `${SMOKE}/pull/3`, state: "open", isDraft: true, mergeability: "mergeable", mergeStatus: "clean", mergeCommit: null }),
    hasExactBodies: true,
  },
  unknownMergeability: {
    name: "open, mergeability not computed yet",
    files: { url: `${SMOKE}/pull/26`, view: "view-open-unknown.json", checks: null, inline: "inline-comments-none.json" },
    seed: view({ url: `${SMOKE}/pull/26`, state: "open", isDraft: true, mergeability: "unknown", mergeStatus: "unknown", mergeCommit: null }),
    hasExactBodies: true,
  },
  conflicting: {
    name: "open, conflicting",
    files: { url: `${SMOKE}/pull/24`, view: "view-conflicting.json", checks: null, inline: "inline-comments-none.json" },
    seed: view({ url: `${SMOKE}/pull/24`, state: "open", isDraft: false, mergeability: "conflicting", mergeStatus: "dirty", mergeCommit: null }),
    hasExactBodies: true,
  },
  inlineComment: {
    name: "open draft, one inline review comment",
    files: { url: `${SMOKE}/pull/25`, view: "view-inline-comment.json", checks: null, inline: "inline-comments.json" },
    seed: view({
      url: `${SMOKE}/pull/25`, state: "open", isDraft: true, mergeability: "mergeable", mergeStatus: "clean", mergeCommit: null,
      reviews: [review("commented", "Konstantin-Babushkin", "2026-11-27T08:19:22Z", "")],
      comments: [comment("Konstantin-Babushkin", "2026-11-27T08:19:23Z", "This line looks off (fixture: an inline review comment).", "fixtures/inline.txt", 2)],
    }),
    hasExactBodies: true,
  },
  changesRequestedInline: {
    name: "closed, changes requested, one inline comment",
    files: { url: `${CLI}/pull/13094`, view: "view-closed-changes-requested.json", checks: null, inline: "inline-comments-changes-requested.json" },
    seed: view({
      url: `${CLI}/pull/13094`, state: "closed", isDraft: false, mergeability: "mergeable", mergeStatus: "blocked", mergeCommit: null,
      reviews: [review("changes-requested", "babakks", "2026-04-04T09:48:40Z",
        "Thanks for the fix. Please remove the irrelevant text from `README.md`.  Also to clean up commit history, please do a forced push.")],
      comments: [
        comment("github-actions", "2026-04-04T09:40:34Z", 475),
        comment("Bahtya", "2026-04-04T10:08:01Z", "Closing in favor of a clean PR with single commit."),
        comment("babakks", "2026-04-04T09:47:23Z", "This seems to be a leftover. Please remove.", "README.md", 106),
      ],
    }),
    hasExactBodies: false,
  },
  failingCheck: {
    name: "open draft with one failing check",
    files: { url: `${SMOKE}/pull/22`, view: "view-failing-check.json", checks: "checks-failing.json", inline: "inline-comments-none.json" },
    seed: view({
      url: `${SMOKE}/pull/22`, state: "open", isDraft: true, mergeability: "mergeable", mergeStatus: "unstable", mergeCommit: null,
      checks: checks({ passing: 0, skipped: 0 }, [FAILING_CHECK]),
    }),
    hasExactBodies: true,
  },
} satisfies Record<string, Scene>;

const ALL_SCENES: ReadonlyArray<Scene> = Object.values(SCENES);
const ref = (url: string): PullRequestRef => ({ project: "/repos/app", url });
const GONE = ref(`${REPO}/pull/99999`);

// What of a PR the contract compares: structure everywhere, long texts by their length.
const shape = (pr: PrView, hasExactBodies: boolean) => {
  const text = (body: string): string | number => (hasExactBodies ? body : body.length);
  return {
    state: pr.state, isDraft: pr.isDraft, mergeability: pr.mergeability, mergeStatus: pr.mergeStatus, mergeCommit: pr.mergeCommit,
    reviews: pr.reviews.map((r) => [r.state, r.author, r.submittedAt, text(r.body)]),
    comments: pr.comments.map((c) => [c.author, c.createdAt, c.path, c.line, text(c.body)]),
  };
};
const checksShape = (checks: ReadonlyArray<PrCheck>) => {
  const count = (state: PrCheck["state"]): number => checks.filter((c) => c.state === state).length;
  return { passing: count("passing"), pending: count("pending"), skipped: count("skipped"), failing: checks.filter((c) => c.state === "failing").map((c) => ({ name: c.name, link: c.link })) };
};

export const githubContract = (subject: GitHubSubject): void => {
  const use = (world: Partial<GitHubWorld> = {}) => subject.make({ scenes: ALL_SCENES, ...world });

  describe(`github port: ${subject.name}`, () => {
    for (const scene of ALL_SCENES) {
      test(`reading a PR that is ${scene.name} gives its state, mergeability, reviews and comments`, async () => {
        const read = await use().port.readPr(ref(scene.seed.url));
        assert.equal(read.kind, "read");
        if (read.kind !== "read") return;
        assert.deepEqual(shape(read.pr, scene.hasExactBodies), shape(scene.seed, scene.hasExactBodies));
        assert.equal(read.pr.url, scene.seed.url);
      });
      test(`reading the checks of a PR that is ${scene.name} gives them by state, the failing ones with their links`, async () => {
        const read = await use().port.readChecks(ref(scene.seed.url));
        assert.equal(read.kind, "read");
        if (read.kind !== "read") return;
        assert.deepEqual(checksShape(read.checks), checksShape(scene.seed.checks));
      });
    }

    test("a PR that does not exist is not-found, not an error", async () => {
      assert.deepEqual(await use().port.readPr(GONE), { kind: "not-found" });
      assert.deepEqual(await use().port.readChecks(GONE), { kind: "not-found" });
    });

    test("with `since`, only the reviews and comments written after it are returned", async () => {
      const read = await use().port.readPr(ref(SCENES.changesRequestedInline.seed.url), { since: "2026-04-04T09:48:00Z" });
      assert.equal(read.kind, "read");
      if (read.kind !== "read") return;
      assert.deepEqual(read.pr.reviews.map((r) => r.author), ["babakks"]);
      assert.deepEqual(read.pr.comments.map((c) => c.author), ["Bahtya"]);
      const later = await use().port.readPr(ref(SCENES.changesRequestedInline.seed.url), { since: "2026-04-05T00:00:00Z" });
      assert.ok(later.kind === "read" && later.pr.reviews.length === 0 && later.pr.comments.length === 0);
    });

    test("the PR of a branch is found by the branch name, and a branch without a PR is not-found", async () => {
      const world = { branches: { "cf/T-0900-the-task": SCENES.draft.seed.url } };
      assert.deepEqual(await use(world).port.findPrForBranch("/repos/app", "cf/T-0900-the-task"), { kind: "found", url: SCENES.draft.seed.url });
      assert.deepEqual(await use(world).port.findPrForBranch("/repos/app", "cf/no-such-branch"), { kind: "not-found" });
    });

    test("creating a PR gives its URL; GitHub refusing it is a failure with GitHub's words", async () => {
      const args = { cwd: "/repos/app", base: "main", head: "cf/T-0900-the-task", title: "T-0900: the task", body: "text", isDraft: true };
      assert.deepEqual(await use({ createdUrl: `${REPO}/pull/200` }).port.createPr(args), { kind: "created", url: `${REPO}/pull/200` });
      const refused = await use({ createFailure: "a pull request for branch already exists" }).port.createPr({ ...args, isDraft: false });
      assert.equal(refused.kind, "failed");
      assert.match(refused.kind === "failed" ? refused.reason : "", /already exists/);
    });

    const TITLE = "T-0110: Optional USD spend limits per task and per day (off by default)";
    test("the open revert PR of a PR is found by the Reverts line of its body", async () => {
      const revert = { prUrl: `${REPO}/pull/79`, revertUrl: `${REPO}/pull/80`, title: `Revert "${TITLE}"`, by: "body" } as const;
      assert.deepEqual(await use({ revert }).port.findRevertPr(ref(revert.prUrl), TITLE), { kind: "found", url: revert.revertUrl });
    });

    test("a revert PR whose body does not name the PR is found by its title", async () => {
      const revert = { prUrl: `${REPO}/pull/9999`, revertUrl: `${REPO}/pull/80`, title: `Revert "${TITLE}"`, by: "title" } as const;
      assert.deepEqual(await use({ revert }).port.findRevertPr(ref(revert.prUrl), TITLE), { kind: "found", url: revert.revertUrl });
    });

    test("no revert PR yet is not-found", async () => {
      assert.deepEqual(await use().port.findRevertPr(ref(`${REPO}/pull/79`), TITLE), { kind: "not-found" });
    });

    test("marking a draft ready is one action; a PR that is not a draft is ready already and nothing is done", async () => {
      const draft = use();
      assert.deepEqual(await driveFlow(draft.port.markReady(ref(SCENES.draft.seed.url))), { kind: "ready" });
      assert.deepEqual(draft.acts(), [`ready ${SCENES.draft.seed.url}`]);
      const open = use();
      assert.deepEqual(await driveFlow(open.port.markReady(ref(SCENES.conflicting.seed.url))), { kind: "ready" });
      assert.deepEqual(open.acts(), []);
      assert.deepEqual(await driveFlow(use().port.markReady(GONE)), { kind: "not-found" });
    });

    let names = 0;
    const merge = (port: GitHubPort, pr: PullRequestRef) => port.mergeInOneStep(pr, "squash", `merge-${++names}`);
    describe("mergeInOneStep", () => {
      test("merging an open PR merges it with the given method; a PR merged already is not merged twice", async () => {
        const open = use();
        assert.deepEqual(await driveFlow(merge(open.port, ref(SCENES.unknownMergeability.seed.url))), { kind: "merged" });
        assert.deepEqual(open.acts(), [`merge ${SCENES.unknownMergeability.seed.url} squash`]);
        const merged = use();
        assert.deepEqual(await driveFlow(merge(merged.port, ref(SCENES.merged.seed.url))), { kind: "merged" });
        assert.deepEqual(merged.acts(), []);
      });

      test("merging a PR that does not exist is a failure that says so, not an error", async () => {
        const gone = await driveFlow(merge(use().port, GONE));
        assert.equal(gone.kind, "failed");
        assert.match(gone.kind === "failed" ? gone.reason : "", /not found/);
      });

      test("a merge GitHub refuses over a conflict is a conflict, with GitHub's message, after it was tried", async () => {
        for (const scene of [SCENES.conflicting, SCENES.unknownMergeability]) {
          const refused = use({ refuseMerge: "Pull request is not mergeable: merge conflicts" });
          const result = await driveFlow(merge(refused.port, ref(scene.seed.url)));
          assert.deepEqual(result, { kind: "conflict", reason: "Pull request is not mergeable: merge conflicts" }, scene.name);
          assert.deepEqual(refused.acts(), [`merge ${scene.seed.url} squash`]);
        }
      });

      test("a merge GitHub refuses for another reason is a failure with GitHub's message", async () => {
        const refused = use({ refuseMerge: "Required status check is expected" });
        assert.deepEqual(await driveFlow(merge(refused.port, ref(SCENES.failingCheck.seed.url))),
          { kind: "failed", reason: "Required status check is expected" });
      });
    });

    test("the same merge inside a step the caller owns fails that step with GitHub's message", async () => {
      const refused = use({ refuseMerge: "Pull request is not mergeable" });
      await assert.rejects(driveFlow(refused.port.mergeWithinStep(ref(SCENES.unknownMergeability.seed.url), "squash")), /not mergeable/);
      assert.deepEqual(await driveFlow(use().port.mergeWithinStep(ref(SCENES.merged.seed.url), "squash")), { kind: "merged" });
      assert.deepEqual(await driveFlow(use().port.mergeWithinStep(GONE, "squash")), { kind: "not-found" });
    });

    test("a try/catch around a refused merge does not catch it: the step fails, as on the real runtime", async () => {
      const refused = use({ refuseMerge: "Pull request is not mergeable" });
      let isCatchRun = false;
      const flow = function* (): Flow<string> {
        try {
          yield* refused.port.mergeWithinStep(ref(SCENES.unknownMergeability.seed.url), "squash");
        } catch {
          isCatchRun = true;
          return "caught";
        }
        return "not reached";
      };
      await assert.rejects(driveFlow(flow()), /not mergeable/);
      assert.equal(isCatchRun, false);
    });

    test("closing an open PR is one action; a PR closed already is left alone", async () => {
      const open = use();
      assert.deepEqual(await driveFlow(open.port.close(ref(SCENES.draft.seed.url))), { kind: "closed" });
      assert.deepEqual(open.acts(), [`close ${SCENES.draft.seed.url}`]);
      const closed = use();
      assert.deepEqual(await driveFlow(closed.port.close(ref(SCENES.closedWithComment.seed.url))), { kind: "closed" });
      assert.deepEqual(closed.acts(), []);
      assert.deepEqual(await driveFlow(use().port.close(GONE)), { kind: "not-found" });
    });

    test("a revert is asked of GitHub for the PR; a refused request is a failure with GitHub's message", async () => {
      const asked = use();
      assert.deepEqual(await driveFlow(asked.port.revert(ref(SCENES.merged.seed.url), "revert-1")), { kind: "requested" });
      assert.deepEqual(asked.acts(), [`revert ${SCENES.merged.seed.url}`]);
      const refused = await driveFlow(use({ revertRefused: true }).port.revert(ref(SCENES.merged.seed.url), "revert-2"));
      assert.equal(refused.kind, "failed");
      assert.match(refused.kind === "failed" ? refused.reason : "", /revert is not available/);
    });

    test("the wait for checks gives the standing GitHub reached, or null when the wait timed out", async () => {
      const standing = { state: "OPEN", checks: "passing" };
      assert.deepEqual(await driveFlow(use({ standing }).port.waitForChecks("yolo-checks-1", ref(SCENES.draft.seed.url), "30 minutes")), standing);
      assert.equal(await driveFlow(use({ standing: null }).port.waitForChecks("yolo-checks-1", ref(SCENES.draft.seed.url), "30 minutes")), null);
    });

    test("after a refused merge: a PR that conflicts with the base is a conflict", async () => {
      assert.deepEqual(await use().port.explainMergeRefusal(ref(SCENES.conflicting.seed.url), "Pull request is not mergeable"), { kind: "conflict" });
    });

    test("after a refused merge: mergeability still unknown and the refusal says merge conflicts is a conflict", async () => {
      assert.deepEqual(await use().port.explainMergeRefusal(ref(SCENES.unknownMergeability.seed.url), "Pull Request has merge conflicts"), { kind: "conflict" });
    });

    test("after a refused merge: mergeability unknown and another refusal is a failure that carries the refusal", async () => {
      const explained = await use().port.explainMergeRefusal(ref(SCENES.unknownMergeability.seed.url), "Base branch policy prohibits the merge");
      assert.equal(explained.kind, "failed");
      assert.match(explained.kind === "failed" ? explained.reason : "", /Base branch policy prohibits the merge/);
    });

    test("after a refused merge: a PR blocked by a rule, or closed, is a failure, not a conflict", async () => {
      assert.equal((await use().port.explainMergeRefusal(ref(SCENES.failingCheck.seed.url), "Required status check is expected")).kind, "failed");
      assert.equal((await use().port.explainMergeRefusal(ref(SCENES.closedWithComment.seed.url), "merge conflicts")).kind, "failed");
    });

    test("after a refused merge: a PR merged meanwhile is merged; a PR that is gone is not-found", async () => {
      assert.deepEqual(await use().port.explainMergeRefusal(ref(SCENES.merged.seed.url), "Pull request is already merged"), { kind: "merged" });
      assert.deepEqual(await use().port.explainMergeRefusal(GONE, "x"), { kind: "not-found" });
    });
  });
};
