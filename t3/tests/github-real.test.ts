// What only the real GitHub adapter does: how it asks `gh`, how it reads what `gh` can answer besides the recordings
// (failures, odd values), and how long it keeps looking. The contract (github-contract.test.ts) covers the answers
// the pipeline relies on; these cover the edges between `gh` and the port.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createGitHub, execGh, type GhRun, type GhRunner } from "../workflows/lib/ports/github.ts";
import type { PullRequestEffects } from "../workflows/lib/ports/engine.ts";
import { Fx, NO_SCHEMAS, bareEngine, driveFlow } from "./fakes/engine.ts";

const PR = { project: "/repos/app", url: "https://github.com/acme/app/pull/7" };
const ok = (stdout: string, stderr = ""): GhRun => ({ code: 0, stdout, stderr });
const fail = (stderr: string, code = 1, stdout = ""): GhRun => ({ code, stdout, stderr });
const VIEW = (over: Record<string, unknown> = {}): string => JSON.stringify({
  state: "OPEN", isDraft: false, mergeable: "MERGEABLE", mergeStateStatus: "CLEAN", mergeCommit: null, reviews: [], comments: [], url: PR.url, ...over,
});

type Setup = {
  readonly calls: string[][]; readonly acts: string[]; readonly pauses: number[]; readonly port: ReturnType<typeof createGitHub>;
  readonly engine: ReturnType<typeof bareEngine>;
};
const setup = (answer: (args: ReadonlyArray<string>, cwd: string) => GhRun | Promise<GhRun>, refuseMerge?: string): Setup => {
  const engine = bareEngine();
  const calls: string[][] = [];
  const acts: string[] = [];
  const pauses: number[] = [];
  const gh: GhRunner = async (args, cwd) => {
    calls.push([cwd, ...args]);
    return answer(args, cwd);
  };
  const effects: PullRequestEffects = {
    act: (pr, action, options) => new Fx(async () => {
      acts.push(`${action} ${pr.url} ${options?.mergeMethod ?? ""}`.trim());
      if (action === "merge" && refuseMerge !== undefined) throw new Error(refuseMerge);
    }),
    waitForChecks: () => new Fx(async () => null),
  };
  const port = createGitHub({ policy, effects, engine: engine.engine, schemas: NO_SCHEMAS, gh, pause: async (s) => { pauses.push(s); } });
  return { calls, acts, pauses, port, engine };
};
const byVerb = (views: Record<string, GhRun>) => (args: ReadonlyArray<string>): GhRun =>
  views[args[0] === "api" ? "api" : `${args[0]} ${args[1]}`] ?? fail(`unexpected gh ${args.join(" ")}`);

test("a PR is read with one view and one comments call, both from the project directory, and never asks for its checks", async () => {
  const s = setup(byVerb({ "pr view": ok(VIEW()), api: ok("[[]]") }));
  const read = await s.port.readPr(PR);
  assert.equal(read.kind, "read");
  assert.deepEqual(s.calls.map((c) => c.slice(0, 3)).sort(), [["/repos/app", "api", "--paginate"], ["/repos/app", "pr", "view"]].sort());
  assert.deepEqual(s.calls.find((c) => c[1] === "api")?.slice(1), ["api", "--paginate", "--slurp", "repos/acme/app/pulls/7/comments?per_page=100"]);
});

test("states, mergeability and merge status that GitHub names are mapped; an unknown merge status is 'other'", async () => {
  const read = async (over: Record<string, unknown>) => {
    const r = await setup(byVerb({ "pr view": ok(VIEW(over)), api: ok("[[]]") })).port.readPr(PR);
    assert.equal(r.kind, "read");
    return r.kind === "read" ? r.pr : (undefined as never);
  };
  assert.equal((await read({ state: "MERGED" })).state, "merged");
  assert.equal((await read({ state: "CLOSED" })).state, "closed");
  assert.equal((await read({ mergeable: "CONFLICTING" })).mergeability, "conflicting");
  assert.equal((await read({ mergeable: "SOMETHING_NEW" })).mergeability, "unknown");
  for (const [raw, want] of [["CLEAN", "clean"], ["DIRTY", "dirty"], ["BEHIND", "behind"], ["BLOCKED", "blocked"], ["UNSTABLE", "unstable"], ["UNKNOWN", "unknown"], ["HAS_HOOKS", "other"]] as const) {
    assert.equal((await read({ mergeStateStatus: raw })).mergeStatus, want, raw);
  }
  assert.equal((await read({ isDraft: true })).isDraft, true);
  assert.equal((await read({ mergeCommit: { oid: "abc" } })).mergeCommit, "abc");
  assert.equal((await read({ mergeCommit: {} })).mergeCommit, null);
});

test("review states are mapped, and an unknown review state counts as a plain comment", async () => {
  const reviews = ["APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING", "FROM_THE_FUTURE"].map((state, i) => ({
    state, body: `b${i}`, submittedAt: `2026-01-0${i + 1}T00:00:00Z`, author: { login: `u${i}` },
  }));
  const r = await setup(byVerb({ "pr view": ok(VIEW({ reviews })), api: ok("[[]]") })).port.readPr(PR);
  assert.ok(r.kind === "read");
  assert.deepEqual(r.pr.reviews.map((x) => x.state), ["approved", "changes-requested", "commented", "dismissed", "pending", "commented"]);
  assert.deepEqual(r.pr.reviews[1], { state: "changes-requested", author: "u1", body: "b1", submittedAt: "2026-01-02T00:00:00Z" });
});

test("check buckets are mapped: pass, fail and cancel, pending, skipping; an unknown bucket is pending", async () => {
  const list = ["pass", "fail", "cancel", "pending", "skipping", "new-bucket"].map((bucket) => ({ name: bucket, state: "X", link: `https://ci/${bucket}`, bucket }));
  const r = await setup(byVerb({ "pr checks": ok(JSON.stringify(list)) })).port.readChecks(PR);
  assert.ok(r.kind === "read");
  assert.deepEqual(r.checks.map((c) => c.state), ["passing", "failing", "failing", "pending", "skipped", "pending"]);
  assert.deepEqual(r.checks[1], { name: "fail", state: "failing", link: "https://ci/fail" });
});

test("gh pr checks that exits non-zero but printed the checks (some failed) still gives the checks", async () => {
  const list = JSON.stringify([{ name: "build", state: "FAILURE", link: "https://ci/b", bucket: "fail" }]);
  const r = await setup(byVerb({ "pr checks": fail("", 1, list) })).port.readChecks(PR);
  assert.ok(r.kind === "read");
  assert.equal(r.checks.length, 1);
});

test("a token that cannot read the checks still reads the PR", async () => {
  const denied = fail("GraphQL: Resource not accessible by personal access token (repository.pullRequest.statusCheckRollup)");
  const s = setup(byVerb({ "pr view": ok(VIEW({ state: "MERGED" })), "pr checks": denied, api: ok("[[]]") }));
  const read = await s.port.readPr(PR);
  assert.ok(read.kind === "read" && read.pr.state === "merged");
});

const DENIED = fail("GraphQL: Resource not accessible by personal access token (repository.pullRequest.statusCheckRollup)");
const run = (workflowName: string, status: string, conclusion: string, n: number) =>
  ({ workflowName, status, conclusion, url: `https://github.com/acme/app/actions/runs/${n}` });
const deniedWith = (runs: GhRun, view: GhRun = ok(JSON.stringify({ headRefOid: "abc123" }))) =>
  setup(byVerb({ "pr checks": DENIED, "pr view": view, "run list": runs }));

test("a token refused the checks reads the Actions runs of the PR head instead: the latest run of each workflow, by its conclusion", async () => {
  const runs = [
    run("ci", "completed", "failure", 9), run("ci", "completed", "success", 8),
    run("lint", "completed", "success", 7), run("e2e", "in_progress", "", 6), run("docs", "completed", "skipped", 5),
    run("deploy", "completed", "timed_out", 4), run("odd", "completed", "new-conclusion", 3),
  ];
  const s = deniedWith(ok(JSON.stringify(runs)));
  const r = await s.port.readChecks(PR);
  assert.ok(r.kind === "read");
  assert.deepEqual(r.checks.map((c) => [c.name, c.state]),
    [["ci", "failing"], ["lint", "passing"], ["e2e", "pending"], ["docs", "skipped"], ["deploy", "failing"], ["odd", "failing"]]);
  assert.equal(r.checks[0]?.link, "https://github.com/acme/app/actions/runs/9");
  assert.deepEqual(s.calls.find((c) => c[1] === "run")?.slice(1), ["run", "list", "-R", "acme/app", "--commit", "abc123", "--limit", "100", "--json", "workflowName,status,conclusion,url"]);
});

test("the Actions runs fallback: no runs is no checks; a failed or unreadable read is a failure naming the command", async () => {
  const none = await deniedWith(ok("[]")).port.readChecks(PR);
  assert.deepEqual(none, { kind: "read", checks: [] });
  const down = await deniedWith(fail("HTTP 502")).port.readChecks(PR);
  assert.match(down.kind === "failed" ? down.reason : "", /gh run list failed \(exit 1\): HTTP 502/);
  const garbage = await deniedWith(ok("{}")).port.readChecks(PR);
  assert.match(garbage.kind === "failed" ? garbage.reason : "", /gh run list gave an unreadable answer/);
  const noHead = await deniedWith(ok("[]"), ok("{}")).port.readChecks(PR);
  assert.match(noHead.kind === "failed" ? noHead.reason : "", /no head commit/);
  const gone = await deniedWith(ok("[]"), fail("no pull requests found for branch")).port.readChecks(PR);
  assert.deepEqual(gone, { kind: "not-found" });
  const viewDown = await deniedWith(ok("[]"), fail("HTTP 500")).port.readChecks(PR);
  assert.match(viewDown.kind === "failed" ? viewDown.reason : "", /gh pr view failed/);
  const notPr = await deniedWith(ok("[]")).port.readChecks({ project: "/repos/app", url: "https://example.com/x" });
  assert.deepEqual(notPr, { kind: "failed", reason: "not a pull request URL: https://example.com/x" });
});

test("an inline comment on an outdated diff keeps its original line; a comment with no line at all has none", async () => {
  const inline = JSON.stringify([
    { user: { login: "a" }, body: "x", created_at: "t1", path: "p.ts", line: 5, original_line: 9 },
    { user: { login: "b" }, body: "y", created_at: "t2", path: "q.ts", line: null, original_line: 9 },
    { user: { login: "c" }, body: "z", created_at: "t3", path: "r.ts", line: null },
  ]);
  const r = await setup(byVerb({ "pr view": ok(VIEW()), api: ok(`[${inline}]`) })).port.readPr(PR);
  assert.ok(r.kind === "read");
  assert.deepEqual(r.pr.comments.map((c) => [c.author, c.path, c.line]), [["a", "p.ts", 5], ["b", "q.ts", 9], ["c", "r.ts", null]]);
});

test("inline comments from every page are read: the comment after `since` that sits on page 2 is returned", async () => {
  const comment = (n: number) => ({ user: { login: "r" }, body: `c${n}`, created_at: `2026-02-01T00:00:${String(n % 60).padStart(2, "0")}Z`, path: "p.ts", line: n });
  const page1 = Array.from({ length: 100 }, (_, i) => ({ ...comment(i), created_at: "2026-01-01T00:00:00Z" }));
  const page2 = [{ ...comment(100), created_at: "2026-03-01T00:00:00Z" }];
  const s = setup(byVerb({ "pr view": ok(VIEW()), api: ok(JSON.stringify([page1, page2])) }));
  const all = await s.port.readPr(PR);
  assert.ok(all.kind === "read");
  assert.deepEqual(all.pr.comments.map((c) => c.body), [...page1, ...page2].map((c) => c.body));
  const later = await s.port.readPr(PR, { since: "2026-02-01T00:00:00Z" });
  assert.ok(later.kind === "read");
  assert.deepEqual(later.pr.comments.map((c) => c.body), ["c100"]);
});

test("`since` is exclusive: a review or comment written exactly at it is not new", async () => {
  const view = VIEW({
    reviews: [{ state: "COMMENTED", body: "", submittedAt: "2026-01-01T00:00:00Z", author: { login: "r" } }],
    comments: [{ body: "c", createdAt: "2026-01-01T00:00:00Z", author: { login: "c" } }],
  });
  const s = setup(byVerb({ "pr view": ok(view), api: ok("[[]]") }));
  const r = await s.port.readPr(PR, { since: "2026-01-01T00:00:00Z" });
  assert.ok(r.kind === "read" && r.pr.reviews.length === 0 && r.pr.comments.length === 0);
  const all = await s.port.readPr(PR);
  assert.ok(all.kind === "read" && all.pr.reviews.length === 1 && all.pr.comments.length === 1);
});

test("a gh failure that is not 'not found' is a failure with gh's words, and says which command failed", async () => {
  const r = await setup(() => fail("error connecting to api.github.com", 4)).port.readPr(PR);
  assert.equal(r.kind, "failed");
  assert.match(r.kind === "failed" ? r.reason : "", /gh pr view failed \(exit 4\): error connecting to api\.github\.com/);
});

test("a gh answer that is not JSON, or has an unknown state, is a failure, not a guess", async () => {
  const garbage = await setup(byVerb({ "pr view": ok("<html>"), api: ok("[[]]") })).port.readPr(PR);
  assert.equal(garbage.kind, "failed");
  const noState = await setup(byVerb({ "pr view": ok(VIEW({ state: "WEIRD" })), api: ok("[[]]") })).port.readPr(PR);
  assert.equal(noState.kind, "failed");
  const badChecks = await setup(byVerb({ "pr checks": fail("boom") })).port.readChecks(PR);
  assert.match(badChecks.kind === "failed" ? badChecks.reason : "", /gh pr checks failed/);
  for (const answer of ["{}", "[{}]", "[[],{}]"]) {
    const badInline = await setup(byVerb({ "pr view": ok(VIEW()), api: ok(answer) })).port.readPr(PR);
    assert.match(badInline.kind === "failed" ? badInline.reason : "", /unreadable/, answer);
  }
  const apiDown = await setup(byVerb({ "pr view": ok(VIEW()), api: fail("HTTP 502") })).port.readPr(PR);
  assert.match(apiDown.kind === "failed" ? apiDown.reason : "", /gh api comments failed/);
});

test("a PR URL that is not a GitHub pull request URL cannot have its comments read", async () => {
  const r = await setup(byVerb({ "pr view": ok(VIEW()) })).port.readPr({ project: "/repos/app", url: "https://example.com/x" });
  assert.deepEqual(r, { kind: "failed", reason: "not a pull request URL: https://example.com/x" });
});

test("a long gh error is cut to its end in the reason", async () => {
  const r = await setup(() => fail(`${"e".repeat(2000)}END`)).port.readPr(PR);
  assert.ok(r.kind === "failed" && r.reason.endsWith("END") && r.reason.length < 900);
});

test("a draft PR is created with --draft; a PR made for a revert is not a draft", async () => {
  const s = setup(() => ok("https://github.com/acme/app/pull/9\n", "Creating pull request\n"));
  const args = { cwd: "/worktrees/t", base: "main", head: "cf/x", title: "T", body: "B" };
  assert.deepEqual(await s.port.createPr({ ...args, isDraft: true }), { kind: "created", url: "https://github.com/acme/app/pull/9" });
  assert.deepEqual(s.calls[0], ["/worktrees/t", "pr", "create", "--draft", "--base", "main", "--head", "cf/x", "--title", "T", "--body", "B"]);
  await s.port.createPr({ ...args, isDraft: false });
  assert.deepEqual(s.calls[1], ["/worktrees/t", "pr", "create", "--base", "main", "--head", "cf/x", "--title", "T", "--body", "B"]);
});

test("gh pr create that succeeds without printing a URL is a failure; the URL is the last http line of its output", async () => {
  const none = await setup(() => ok("done\n")).port.createPr({ cwd: "/w", base: "main", head: "h", title: "t", body: "b", isDraft: true });
  assert.equal(none.kind, "failed");
  const last = await setup(() => ok("https://a/1\nhttps://a/2\n")).port.createPr({ cwd: "/w", base: "main", head: "h", title: "t", body: "b", isDraft: true });
  assert.deepEqual(last, { kind: "created", url: "https://a/2" });
});

test("looking up a branch: gh's 'no pull requests found' is not-found, any other failure is a failure, an answer without URL is a failure", async () => {
  assert.deepEqual(await setup(() => fail('no pull requests found for branch "x"')).port.findPrForBranch("/w", "x"), { kind: "not-found" });
  assert.equal((await setup(() => fail("network down")).port.findPrForBranch("/w", "x")).kind, "failed");
  assert.equal((await setup(() => ok("{}")).port.findPrForBranch("/w", "x")).kind, "failed");
  const s = setup(() => ok('{"url":"https://github.com/acme/app/pull/3"}'));
  assert.deepEqual(await s.port.findPrForBranch("/w", "cf/x"), { kind: "found", url: "https://github.com/acme/app/pull/3" });
  assert.deepEqual(s.calls[0], ["/w", "pr", "view", "cf/x", "--json", "url"]);
});

test("the revert PR is looked for six times, ten seconds apart, and not-found is the answer when GitHub never lists it", async () => {
  const s = setup(() => ok("[]"));
  assert.deepEqual(await s.port.findRevertPr(PR, "T-1: title"), { kind: "not-found" });
  assert.equal(s.calls.length, 6);
  assert.deepEqual(s.pauses, [10, 10, 10, 10, 10]);
});

test("the revert PR found on a later look ends the looking; a gh that keeps failing is a failure, not 'not found'", async () => {
  let looks = 0;
  const revert = JSON.stringify([{ url: "https://github.com/acme/app/pull/8", title: 'Revert "T-1: title"', body: "Reverts acme/app#7" }]);
  const later = setup(() => ok(++looks < 3 ? "[]" : revert));
  assert.deepEqual(await later.port.findRevertPr(PR, "T-1: title"), { kind: "found", url: "https://github.com/acme/app/pull/8" });
  assert.equal(later.calls.length, 3);
  const down = await setup(() => fail("rate limited")).port.findRevertPr(PR, "T-1: title");
  assert.equal(down.kind, "failed");
  assert.match(down.kind === "failed" ? down.reason : "", /gh pr list failed/);
  const garbage = await setup(() => ok("nope")).port.findRevertPr(PR, "T-1: title");
  assert.equal(garbage.kind, "failed");
});

test("after a refused merge, a view that fails stops the re-reading and is reported", async () => {
  const s = setup(() => fail("network down"));
  const r = await s.port.explainMergeRefusal(PR, "refused");
  assert.equal(r.kind, "failed");
  assert.equal(s.calls.length, 1);
});

test("the refusal that is reported is the one GitHub gave, cut to its end when long", async () => {
  const r = await setup(byVerb({ "pr view": ok(VIEW({ mergeStateStatus: "BLOCKED" })) })).port.explainMergeRefusal(PR, `${"r".repeat(2000)}END`);
  assert.ok(r.kind === "failed" && r.reason.startsWith("merge refused: …") && r.reason.endsWith("END"));
});

test("marking ready, merging and closing read the PR first and act only when needed, with the merge method", async () => {
  const draft = setup(byVerb({ "pr view": ok(VIEW({ isDraft: true })) }));
  await driveFlow(draft.port.markReady(PR));
  assert.deepEqual(draft.acts, ["ready https://github.com/acme/app/pull/7"]);
  const open = setup(byVerb({ "pr view": ok(VIEW()) }));
  await driveFlow(open.port.mergeInOneStep(PR, "rebase", "m"));
  await driveFlow(open.port.close(PR));
  assert.deepEqual(open.acts, ["merge https://github.com/acme/app/pull/7 rebase", "close https://github.com/acme/app/pull/7"]);
  const gone = setup(() => fail("network down"));
  assert.equal((await driveFlow(gone.port.markReady(PR))).kind, "failed");
  assert.equal((await driveFlow(gone.port.mergeInOneStep(PR, "squash", "m"))).kind, "failed");
  assert.equal((await driveFlow(gone.port.close(PR))).kind, "failed");
  assert.deepEqual(gone.acts, []);
});

test("closing a merged PR is left to GitHub: the action is asked, GitHub refuses it", async () => {
  const merged = setup(byVerb({ "pr view": ok(VIEW({ state: "MERGED" })) }));
  await driveFlow(merged.port.close(PR));
  assert.deepEqual(merged.acts, ["close https://github.com/acme/app/pull/7"]);
});

test("execGh reports a command that fails as a non-zero code with its output, never as a throw", async () => {
  const run = await execGh(["definitely-not-a-gh-command"], process.cwd());
  assert.notEqual(run.code, 0);
  assert.equal(typeof run.stderr, "string");
});

test("a merge is one journaled step that holds the verdict; a refusal is read inside it, no second step", async () => {
  const merged = setup(byVerb({ "pr view": ok(VIEW()) }));
  assert.deepEqual(await driveFlow(merged.port.mergeInOneStep(PR, "squash", "yolo-merge-1")), { kind: "merged" });
  assert.deepEqual(merged.engine.stepNames(), ["yolo-merge-1:step"]);
  assert.deepEqual(merged.engine.journal[0].value, { kind: "merged", reason: "" });

  const conflict = setup(byVerb({ "pr view": ok(VIEW({ mergeable: "CONFLICTING", mergeStateStatus: "DIRTY" })) }), "not mergeable");
  assert.deepEqual(await driveFlow(conflict.port.mergeInOneStep(PR, "squash", "yolo-merge-1")), { kind: "conflict", reason: "not mergeable" });
  assert.deepEqual(conflict.engine.stepNames(), ["yolo-merge-1:step"]);
  assert.deepEqual(conflict.engine.journal[0].value, { kind: "conflict", reason: "not mergeable" });

  const blocked = setup(byVerb({ "pr view": ok(VIEW({ mergeStateStatus: "BLOCKED" })) }), "Base branch policy prohibits the merge");
  assert.deepEqual(await driveFlow(blocked.port.mergeInOneStep(PR, "squash", "yolo-merge-1")), { kind: "failed", reason: "Base branch policy prohibits the merge" });

  const meanwhile = setup(byVerb({ "pr view": ok(VIEW({ state: "MERGED" })) }), "already merged");
  assert.deepEqual(await driveFlow(meanwhile.port.mergeInOneStep(PR, "squash", "yolo-merge-1")), { kind: "merged" });
  assert.deepEqual(meanwhile.acts, [], "a PR merged already is not merged again");
});

test("a merge whose PR cannot be read is a failed merge with the read failure as the reason", async () => {
  const s = setup(() => fail("HTTP 502"));
  const result = await driveFlow(s.port.mergeInOneStep(PR, "squash", "yolo-merge-1"));
  assert.equal(result.kind, "failed");
  assert.match(result.kind === "failed" ? result.reason : "", /gh pr view failed \(exit 1\): HTTP 502/);
  assert.deepEqual(s.acts, []);
});

test("a merge replayed from its journaled verdict does not ask GitHub or T3 again", async () => {
  for (const [journaled, want] of [
    [{ kind: "merged", reason: "" }, { kind: "merged" }],
    [{ kind: "conflict", reason: "merge conflicts" }, { kind: "conflict", reason: "merge conflicts" }],
    [{ kind: "failed", reason: "blocked" }, { kind: "failed", reason: "blocked" }],
  ] as const) {
    const s = setup(() => fail("must not be called"));
    s.engine.journal.push({ name: "yolo-merge-1", kind: "step", value: journaled });
    assert.deepEqual(await driveFlow(s.port.mergeInOneStep(PR, "squash", "yolo-merge-1")), want);
    assert.equal(s.calls.length, 0);
    assert.deepEqual(s.acts, []);
  }
});

test("a revert is one journaled try step; GitHub refusing it is a failure value", async () => {
  const ok1 = setup(byVerb({}));
  assert.deepEqual(await driveFlow(ok1.port.revert(PR, "yolo-revert")), { kind: "requested" });
  assert.deepEqual(ok1.acts, ["revert https://github.com/acme/app/pull/7"]);
  assert.deepEqual(ok1.engine.stepNames(), ["yolo-revert:step"]);
});
