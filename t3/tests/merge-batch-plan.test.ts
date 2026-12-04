// The pure decisions of `cf merge-batch` (L82): chunks, the squash marker, the triggers of a workflow file, which workflows a chunk
// dispatches, how a deploy run is judged, and the texts of a stop and a finish.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as B from "../workflows/lib/merge-batch-plan.ts";
import type { WorkflowRunInfo } from "../workflows/lib/ports/github.ts";

// ---------- settings and refusals ----------

test("the settings default to no ignored workflow and a one-hour deploy wait, and take what the repo config gives", () => {
  assert.deepEqual(B.batchSettings(undefined), { ignoreWorkflows: [], deployTimeoutMinutes: 60 });
  assert.deepEqual(B.batchSettings({}), { ignoreWorkflows: [], deployTimeoutMinutes: 60 });
  assert.deepEqual(B.batchSettings({ ignoreWorkflows: ["ci.yml"], deployTimeoutMinutes: 15 }), { ignoreWorkflows: ["ci.yml"], deployTimeoutMinutes: 15 });
  assert.equal(B.batchSettings({ deployTimeoutMinutes: 0 }).deployTimeoutMinutes, 60);
  assert.equal(B.batchSettings({ deployTimeoutMinutes: -5 }).deployTimeoutMinutes, 60);
});

test("only a squash merge can carry the marker, and a runtime repo is refused", () => {
  assert.deepEqual(B.configRefusals({ mergeMethod: "squash" }), []);
  assert.deepEqual(B.configRefusals({ mergeMethod: "squash", runtime: { enabled: false } }), []);
  assert.deepEqual(B.configRefusals({ mergeMethod: "squash", runtime: {} }), []);
  assert.deepEqual(B.configRefusals({ mergeMethod: "merge" }), []);
  assert.match(B.configRefusals({ mergeMethod: "rebase" }).join(), /mergeMethod is rebase: only a squash or a merge commit has a message that can carry \[skip ci\]/);
  assert.match(B.configRefusals({ mergeMethod: "squash", runtime: { enabled: true } }).join(), /runtime\.enabled is on: each task's run would run its own post-merge live check/);
  assert.equal(B.configRefusals({ mergeMethod: "rebase", runtime: { enabled: true } }).length, 2);
});

// ---------- chunks and the message ----------

test("a list is cut into chunks of the size, the last one shorter; an exact multiple has no empty chunk", () => {
  assert.deepEqual(B.chunksOf([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(B.chunksOf([1, 2, 3, 4], 2), [[1, 2], [3, 4]]);
  assert.deepEqual(B.chunksOf([1, 2], 10), [[1, 2]]);
  assert.deepEqual(B.chunksOf([1, 2], 1), [[1], [2]]);
  assert.deepEqual(B.chunksOf([], 3), []);
});

test("the squash subject is GitHub's `<title> (#<n>)` and the marker is the last line of the body, on its own", () => {
  assert.deepEqual(B.squashMessage({ title: "T-1: fix it", number: 12, body: "Why\n\nHow\n" }), {
    subject: "T-1: fix it (#12)",
    body: "Why\n\nHow\n\n[skip ci]",
  });
  assert.equal(B.squashMessage({ title: "t", number: 1, body: "" }).body, "[skip ci]");
  assert.equal(B.squashMessage({ title: "t", number: 1, body: " \n " }).body, "[skip ci]");
});

test("a merge commit's message is GitHub's own subject and the PR title, with the marker on the last line; the method picks the message", () => {
  const pr = { title: "T-1: fix it", number: 12, body: "Why", headRef: "cf/T-1-fix-it" };
  assert.deepEqual(B.mergeCommitMessage(pr, "acme"), { subject: "Merge pull request #12 from acme/cf/T-1-fix-it", body: "T-1: fix it\n\n[skip ci]" });
  assert.deepEqual(B.commitMessage("merge", pr, "acme"), B.mergeCommitMessage(pr, "acme"));
  assert.deepEqual(B.commitMessage("squash", pr, "acme"), B.squashMessage(pr));
  assert.ok(B.mergeCommitMessage({ ...pr, title: "x".repeat(50000) }, "a").body.endsWith("…\n\n[skip ci]"));
});

test("a very long description is cut and the marker still ends the message", () => {
  const long = B.squashMessage({ title: "t", number: 1, body: "x".repeat(50000) }).body;
  assert.ok(long.length < 20100);
  assert.ok(long.endsWith("…\n\n[skip ci]"));
});

// ---------- workflow files ----------

const read = (text: string): Extract<B.WorkflowFile, { kind: "read" }> => {
  const parsed = B.parseWorkflow("w.yml", text);
  assert.equal(parsed.kind, "read", JSON.stringify(parsed));
  return parsed as Extract<B.WorkflowFile, { kind: "read" }>;
};
const unreadable = (text: string): string => {
  const parsed = B.parseWorkflow("w.yml", text);
  assert.equal(parsed.kind, "unreadable");
  return (parsed as Extract<B.WorkflowFile, { kind: "unreadable" }>).reason;
};
const NO_FILTERS = { branches: null, branchesIgnore: null, paths: null, pathsIgnore: null, isTagOnly: false };

test("a block `on:` with push paths and a workflow_dispatch is read", () => {
  const w = read([
    "name: side-backend",
    "on:",
    "  push:",
    "    branches: [main]",
    "    paths:",
    "      - 'side_backend/**'   # the service",
    "      - \"libs/*.py\"",
    "      - '!docs/**'",
    "  workflow_dispatch:",
    "jobs:",
    "  build:",
    "    runs-on: ubuntu-latest",
    "    steps:",
    "      - run: |",
    "          echo on:",
    "",
  ].join("\n"));
  assert.deepEqual(w.push, { ...NO_FILTERS, branches: ["main"], paths: ["side_backend/**", "libs/*.py", "!docs/**"] });
  assert.equal(w.isDispatchable, true);
  assert.equal(w.isPushGated, false);
  assert.equal(w.file, "w.yml");
});

test("the list items of a key may sit at the key's own indent", () => {
  const w = read("on:\n  push:\n    paths:\n    - a/**\n    - b/**\n  pull_request:\n");
  assert.deepEqual(w.push?.paths, ["a/**", "b/**"]);
  assert.equal(w.isDispatchable, false);
});

test("`on` as one event, a list of events, or a quoted key is read", () => {
  assert.deepEqual(read("on: push\n").push, NO_FILTERS);
  assert.equal(read("on: workflow_dispatch\n").push, null);
  assert.equal(read("on: workflow_dispatch\n").isDispatchable, true);
  const many = read("on: [push, workflow_dispatch]\n");
  assert.deepEqual(many.push, NO_FILTERS);
  assert.equal(many.isDispatchable, true);
  assert.deepEqual(read('"on":\n  push:\n').push, NO_FILTERS);
  assert.deepEqual(read("'on':\n  push:\n").push, NO_FILTERS);
  assert.deepEqual(read("true:\n  push:\n").push, NO_FILTERS);
});

test("push filters: branches, branches-ignore, paths-ignore, flow lists, one pattern as a scalar, tags only", () => {
  const w = read("on:\n  push:\n    branches-ignore: ['feature/**', dev]\n    paths-ignore:\n      - '**.md'\n");
  assert.deepEqual(w.push, { ...NO_FILTERS, branchesIgnore: ["feature/**", "dev"], pathsIgnore: ["**.md"] });
  assert.deepEqual(read("on:\n  push:\n    branches: main\n").push?.branches, ["main"]);
  assert.equal(read("on:\n  push:\n    tags: ['v*']\n").push?.isTagOnly, true);
  assert.equal(read("on:\n  push:\n    tags-ignore: ['v*']\n").push?.isTagOnly, true);
  assert.equal(read("on:\n  push:\n    branches: [main]\n    tags: ['v*']\n").push?.isTagOnly, false);
  assert.equal(read("on:\n  push:\n    branches-ignore: [x]\n    tags: ['v*']\n").push?.isTagOnly, false);
});

test("a workflow with no push trigger has no push; an empty `on:` too", () => {
  assert.equal(read("on:\n  pull_request:\n  schedule:\n").push, null);
  assert.equal(read("on:\njobs:\n  a: {}\n").push, null);
});

test("a job gated on the push event is flagged, however the quotes sit", () => {
  assert.equal(read("on: push\njobs:\n  build:\n    if: github.event_name == 'push'\n").isPushGated, true);
  assert.equal(read('on: push\njobs:\n  build:\n    if: ${{ github.event_name=="push" }}\n').isPushGated, true);
  assert.equal(read("on: push\njobs:\n  build:\n    if: github.event_name == 'pull_request'\n").isPushGated, false);
});

test("a comment after a value, and a hash inside quotes, are told apart", () => {
  const w = read("on:\n  push:\n    paths:\n      - 'a#b/**' # a comment\n      - c/**\n");
  assert.deepEqual(w.push?.paths, ["a#b/**", "c/**"]);
});

test("a workflow file that cannot be read is unreadable and says why, never read as 'no trigger'", () => {
  assert.match(unreadable("name: x\njobs: {}\n"), /no top-level `on:`/);
  assert.match(unreadable("on: { push: { paths: [a] } }\n"), /not a plain value/);
  assert.match(unreadable("on: [push, \n"), /a list that does not end on its line/);
  assert.match(unreadable("on:\n  push:\n    paths:\n      - a: b\n"), /a list item that is not a plain value/);
  assert.match(unreadable("on:\n  push:\n    paths:\n      -\n"), /a list item that is not a plain value/);
  assert.match(unreadable("on:\n  push:\n    paths: |\n      a\n"), /not a plain value/);
  assert.match(unreadable("on:\n  push:\n    paths: *anchor\n"), /not a plain value/);
  assert.match(unreadable("on:\n  push:\n    names: [a]\n"), /push\.names is not a filter this reads/);
  assert.match(unreadable("on:\n  push: main\n"), /push has a value that is not a block of filters/);
  assert.match(unreadable("on:\n  push: [main]\n"), /push has a value that is not a block of filters/);
  assert.match(unreadable("on:\n  push:\n    paths:\n      b: c\n"), /push\.paths is not a list of patterns/);
  assert.match(unreadable("on:\n\tpush:\n"), /a tab in the indentation/);
  assert.match(unreadable("on:\n  push:\n    paths:\n      - '[z-a]'\n"), /Invalid regular expression/);
  assert.match(unreadable("on:\n  push:\n    paths:\n      - '?x'\n"), /Nothing to repeat/);
  assert.match(unreadable("on:\n  push:\n  weird line without colon\n"), /not a key/);
  assert.match(unreadable("on:\n    push:\n  paths:\n"), /unexpected indent/);
});

// ---------- filter patterns ----------

test("`*` stops at a slash, `**` does not, `**/` may match nothing", () => {
  const match = (pattern: string, text: string): boolean => B.globRegex(pattern).test(text);
  assert.equal(match("side_backend/**", "side_backend/app/main.py"), true);
  assert.equal(match("side_backend/**", "side_backend/"), true);
  assert.equal(match("side_backend/**", "other/side_backend/x"), false);
  assert.equal(match("docs/*.md", "docs/a.md"), true);
  assert.equal(match("docs/*.md", "docs/sub/a.md"), false);
  assert.equal(match("**.md", "docs/sub/a.md"), true);
  assert.equal(match("**/*.js", "a/b/c.js"), true);
  assert.equal(match("**/*.js", "c.js"), true);
  assert.equal(match("*.js", "a/c.js"), false);
  assert.equal(match("a.b", "axb"), false);
  assert.equal(match("a(b)", "a(b)"), true);
  assert.equal(match("v[0-9]+", "v123"), true);
  assert.equal(match("v[0-9]+", "va"), false);
  assert.equal(match("releases/v?", "releases/v"), true);
  assert.equal(match("a[b", "a[b"), true);
  assert.equal(match("a+", "aaa"), true);
  assert.equal(match("exact.txt", "exact.txt"), true);
  assert.equal(match("exact.txt", "exact.txt2"), false);
  assert.equal(match("exact.txt", "xexact.txt"), false);
});

test("patterns are read in order and a `!` pattern takes a match back", () => {
  assert.equal(B.matchesFilter(["src/**"], "src/a.ts"), true);
  assert.equal(B.matchesFilter(["src/**"], "lib/a.ts"), false);
  assert.equal(B.matchesFilter(["src/**", "!src/docs/**"], "src/docs/a.md"), false);
  assert.equal(B.matchesFilter(["src/**", "!src/docs/**"], "src/a.ts"), true);
  assert.equal(B.matchesFilter(["!src/docs/**", "src/**"], "src/docs/a.md"), true);
  assert.equal(B.matchesFilter([], "src/a.ts"), false);
});

const push = (over: Partial<B.PushTrigger> = {}): B.PushTrigger => ({ ...NO_FILTERS, ...over });

test("a push starts a workflow by its branch and path filters", () => {
  assert.equal(B.pushStarts(push(), "main", ["any.txt"]), true);
  assert.equal(B.pushStarts(push({ isTagOnly: true }), "main", ["any.txt"]), false);
  assert.equal(B.pushStarts(push({ branches: ["main"] }), "main", ["a"]), true);
  assert.equal(B.pushStarts(push({ branches: ["release/**"] }), "main", ["a"]), false);
  assert.equal(B.pushStarts(push({ branchesIgnore: ["main"] }), "main", ["a"]), false);
  assert.equal(B.pushStarts(push({ branchesIgnore: ["dev"] }), "main", ["a"]), true);
  assert.equal(B.pushStarts(push({ paths: ["api/**"] }), "main", ["web/a.ts", "api/b.py"]), true);
  assert.equal(B.pushStarts(push({ paths: ["api/**"] }), "main", ["web/a.ts"]), false);
  assert.equal(B.pushStarts(push({ paths: ["api/**"] }), "main", []), false);
  assert.equal(B.pushStarts(push({ pathsIgnore: ["**.md"] }), "main", ["a.md", "b.ts"]), true);
  assert.equal(B.pushStarts(push({ pathsIgnore: ["**.md"] }), "main", ["a.md", "docs/b.md"]), false);
  assert.equal(B.pushStarts(push({ branches: ["main"], paths: ["api/**"] }), "main", ["web/a.ts"]), false);
  assert.equal(B.pushStarts(push({ branches: ["dev"], paths: ["api/**"] }), "main", ["api/a.py"]), false);
});

// ---------- what a chunk dispatches ----------

const wf = (file: string, over: Partial<Extract<B.WorkflowFile, { kind: "read" }>> = {}): B.WorkflowFile =>
  ({ kind: "read", file, push: push({ paths: [`${file.replace(".yml", "")}/**`] }), isDispatchable: true, isPushGated: false, ...over });

test("a chunk dispatches each workflow whose paths match the union of its files, in the order of the repo's files", () => {
  const workflows = [wf("side-backend.yml"), wf("storefront.yml"), wf("saleor.yml")];
  const d = B.dispatchFor(workflows, ["side-backend/a.py", "saleor/b.py"], "main", []);
  assert.deepEqual(d, { toDispatch: ["side-backend.yml", "saleor.yml"], cannotDispatch: [], unreadable: [], pushGated: [] });
});

test("a docs-only chunk dispatches nothing", () => {
  assert.deepEqual(B.dispatchFor([wf("side-backend.yml")], ["README.md"], "main", []).toDispatch, []);
});

test("a workflow with no push trigger, or a push to another branch, is not dispatched", () => {
  const workflows = [wf("a.yml", { push: null }), wf("b.yml", { push: push({ branches: ["release"] }) })];
  assert.deepEqual(B.dispatchFor(workflows, ["x"], "main", []).toDispatch, []);
});

test("a workflow that starts on the push but cannot be dispatched is named, unless the config says it needs no run", () => {
  const ci = wf("ci.yml", { push: push(), isDispatchable: false });
  assert.deepEqual(B.dispatchFor([ci], ["x"], "main", []).cannotDispatch, ["ci.yml"]);
  const ignored = B.dispatchFor([ci, wf("api.yml")], ["api/x"], "main", ["ci.yml"]);
  assert.deepEqual(ignored.cannotDispatch, []);
  assert.deepEqual(ignored.toDispatch, ["api.yml"]);
  assert.deepEqual(B.dispatchFor([wf("api.yml")], ["api/x"], "main", ["api.yml"]).toDispatch, [], "an ignored workflow is not dispatched either");
});

test("a dispatched workflow with a job gated on the push event is flagged, and an unreadable file is named with its reason", () => {
  const gated = B.dispatchFor([wf("storefront.yml", { isPushGated: true })], ["storefront/x"], "main", []);
  assert.deepEqual(gated.toDispatch, ["storefront.yml"]);
  assert.deepEqual(gated.pushGated, ["storefront.yml"]);
  const broken = B.dispatchFor([{ kind: "unreadable", file: "x.yml", reason: "no top-level `on:`" }], ["a"], "main", []);
  assert.deepEqual(broken.unreadable, ["x.yml (no top-level `on:`)"]);
});

test("the problems of a dispatch say what to do about each", () => {
  const problems = B.dispatchProblems({ toDispatch: [], cannotDispatch: ["ci.yml"], unreadable: ["x.yml (bad)"], pushGated: [] });
  assert.equal(problems.length, 2);
  assert.match(problems[0]!, /^ci\.yml starts on this chunk's push but has no workflow_dispatch trigger.*mergeBatch\.ignoreWorkflows/);
  assert.equal(problems[1], "cannot read the triggers of x.yml (bad)");
  assert.deepEqual(B.dispatchProblems({ toDispatch: ["a.yml"], cannotDispatch: [], unreadable: [], pushGated: ["a.yml"] }), []);
});

// ---------- the plan ----------

const pr = (id: string, files: string[], over: Partial<B.PlanPr> = {}): B.PlanPr & { files: string[] } =>
  ({ id, url: `https://github.com/acme/app/pull/${id.slice(2)}`, number: Number(id.slice(2)), title: `title ${id}`, isDraft: false, fileCount: files.length, files, ...over });

test("the union of files is sorted and has each path once", () => {
  assert.deepEqual(B.unionOf([["b", "a"], ["c", "a"]]), ["a", "b", "c"]);
});

test("the plan cuts the PRs into chunks and decides each chunk's dispatch on the union of its files", () => {
  const prs = [pr("T-1", ["side-backend/a.py"]), pr("T-2", ["README.md"]), pr("T-3", ["storefront/x.ts"])];
  const plan = B.buildPlan(prs, 2, "main", [wf("side-backend.yml"), wf("storefront.yml")], []);
  assert.equal(plan.size, 2);
  assert.equal(plan.baseRef, "main");
  assert.equal(plan.chunks.length, 2);
  assert.deepEqual(plan.chunks[0]!.prs.map((p) => p.id), ["T-1", "T-2"]);
  assert.deepEqual(plan.chunks[0]!.files, ["README.md", "side-backend/a.py"]);
  assert.deepEqual(plan.chunks[0]!.dispatch.toDispatch, ["side-backend.yml"]);
  assert.deepEqual(plan.chunks[1]!.dispatch.toDispatch, ["storefront.yml"]);
  assert.equal("files" in plan.chunks[0]!.prs[0]!, false, "a PR's own file list is not kept in the plan");
  assert.deepEqual(B.planProblems(plan), []);
});

test("the example of the task: a skipped PR's workflow is dispatched though the last PR changes only another path", () => {
  const prs = [pr("T-3", ["side-backend/a.py"]), pr("T-10", ["storefront/b.ts"])];
  const chunk = B.buildPlan(prs, 10, "main", [wf("side-backend.yml"), wf("storefront.yml")], []).chunks[0]!;
  assert.deepEqual(chunk.dispatch.toDispatch, ["side-backend.yml", "storefront.yml"]);
});

test("a plan has a problem for each chunk that cannot be dispatched, numbered from one", () => {
  const ci = wf("ci.yml", { push: push(), isDispatchable: false });
  const plan = B.buildPlan([pr("T-1", ["a"]), pr("T-2", ["b"])], 1, "main", [ci], []);
  assert.deepEqual(B.planProblems(plan).map((p) => p.slice(0, 22)), ["chunk 1: ci.yml starts", "chunk 2: ci.yml starts"]);
});

test("the dry run shows the chunks, the marker on every PR, the dispatch commands and the live test", () => {
  const prs = [pr("T-1", ["side-backend/a.py"], { isDraft: true }), pr("T-2", ["README.md"]), pr("T-3", ["storefront/x.ts"])];
  const plan = B.buildPlan(prs, 2, "main", [wf("side-backend.yml"), wf("storefront.yml", { isPushGated: true })], []);
  assert.deepEqual(B.planLines(plan, { repo: "miracare", postMergeCommand: "make live" }), [
    "merge-batch miracare: 3 PRs, size 2 -> 2 chunks, merged in the order given",
    "",
    "chunk 1/2: 2 PRs, all merged with [skip ci] (one deploy unit)",
    "  1. T-1  #1  title T-1  (1 file, draft: marked ready first)  [skip ci]",
    "  2. T-2  #2  title T-2  (1 file)  [skip ci]",
    "  deploy after the last merge: gh workflow run side-backend.yml --ref main",
    "  live test after the deploy has finished: make live",
    "",
    "chunk 2/2: 1 PR, all merged with [skip ci] (one deploy unit)",
    "  1. T-3  #3  title T-3  (1 file)  [skip ci]",
    "  deploy after the last merge: gh workflow run storefront.yml --ref main",
    "  WARNING storefront.yml has a job gated on github.event_name == 'push': a dispatch will not run it",
    "  live test after the deploy has finished: make live",
    "",
    "A PR that fails to merge stops the batch: the PRs merged before it stay merged and are NOT deployed.",
  ]);
});

test("the dry run says when nothing is dispatched, when no live test is set, and what is refused", () => {
  const ci = wf("ci.yml", { push: push(), isDispatchable: false });
  const lines = B.planLines(B.buildPlan([pr("T-1", ["README.md"])], 10, "main", [ci], []), { repo: "r", postMergeCommand: null });
  assert.equal(lines[0], "merge-batch r: 1 PR, size 10 -> 1 chunk, merged in the order given");
  assert.ok(lines.some((l) => l.startsWith("  REFUSED ci.yml starts on this chunk's push")));
  assert.ok(lines.includes("  live test: none (postMerge.command is not set)"));
  const plain = B.planLines(B.buildPlan([pr("T-1", ["README.md"])], 10, "main", [wf("a.yml")], []), { repo: "r", postMergeCommand: null });
  assert.ok(plain.includes("  deploy: no workflow's paths match this chunk's files, nothing is dispatched"));
});

// ---------- a deploy run ----------

const run = (id: number, status: string, conclusion = "", url = ""): WorkflowRunInfo => ({ id, status, conclusion, url });

test("a deploy is judged on the runs the dispatch added, not on the runs that were there before", () => {
  assert.deepEqual(B.deployState([1], []), { kind: "pending", detail: "no run of the dispatch is listed yet" });
  assert.equal(B.deployState([1], [run(1, "completed", "failure")]).kind, "pending");
  assert.equal(B.deployState([1], [run(1, "completed", "success")]).kind, "pending");
  assert.deepEqual(B.deployState([1], [run(2, "queued", "", "u2"), run(1, "completed", "success")]), { kind: "pending", detail: "run u2 is queued" });
  assert.deepEqual(B.deployState([1], [run(2, "in_progress")]), { kind: "pending", detail: "run 2 is in_progress" });
  assert.deepEqual(B.deployState([1], [run(2, "completed", "success", "u2")]), { kind: "success", detail: "run u2 succeeded" });
  assert.deepEqual(B.deployState([], [run(7, "completed", "success")]), { kind: "success", detail: "run 7 succeeded" });
});

test("a failed run is a failure whatever its conclusion is, and any failed run counts even while another still runs", () => {
  assert.deepEqual(B.deployState([], [run(2, "completed", "failure", "u2")]), { kind: "failed", detail: "run u2 ended failure" });
  assert.equal(B.deployState([], [run(2, "completed", "cancelled")]).kind, "failed");
  assert.equal(B.deployState([], [run(2, "completed", "skipped")]).kind, "failed");
  assert.deepEqual(B.deployState([], [run(2, "completed", "")]), { kind: "failed", detail: "run 2 ended without a conclusion" });
  assert.equal(B.deployState([], [run(3, "in_progress"), run(2, "completed", "failure")]).kind, "failed");
});

// ---------- reports ----------

const m = (id: string, commit = "0123456789abcdef"): B.MergedPr => ({ id, url: `https://github.com/acme/app/pull/${id.slice(2)}`, commit });
const state = (over: Partial<B.BatchState> = {}): B.BatchState =>
  ({ repo: "miracare", done: [], merged: [], unmerged: [], commands: [], ...over });

test("a stop at a merge says what is merged and deployed, what is merged and NOT deployed, and what is not merged", () => {
  const text = B.mergeStopReport(
    state({ done: [m("T-1")], merged: [m("T-2"), m("T-3")], unmerged: ["T-4 https://github.com/acme/app/pull/4", "T-5 https://github.com/acme/app/pull/5"], commands: ["gh workflow run a.yml --ref main"] }),
    "T-4 did not merge (conflict): x",
  );
  assert.deepEqual(text.split("\n"), [
    "merge-batch miracare stopped: T-4 did not merge (conflict): x",
    "merged and deployed in earlier chunks: T-1 https://github.com/acme/app/pull/1 (012345678)",
    "merged in this chunk and NOT deployed ([skip ci], no workflow dispatched, no live test run): T-2 https://github.com/acme/app/pull/2 (012345678), T-3 https://github.com/acme/app/pull/3 (012345678)",
    "not merged: T-4 https://github.com/acme/app/pull/4, T-5 https://github.com/acme/app/pull/5",
    "to deploy what is merged, by hand: gh workflow run a.yml --ref main",
    "The batch does not continue by itself: fix the cause, then run cf merge-batch again for the PRs listed as not merged.",
  ]);
});

test("a stop with nothing merged has no hand-deploy line, and says none for an empty list", () => {
  const text = B.mergeStopReport(state({ unmerged: ["T-1 u"], commands: ["gh workflow run a.yml --ref main"] }), "r");
  assert.ok(text.includes("merged and deployed in earlier chunks: none"));
  assert.ok(text.includes("NOT deployed ([skip ci], no workflow dispatched, no live test run): none"));
  assert.ok(!text.includes("by hand"));
  assert.ok(!B.mergeStopReport(state({ merged: [m("T-1")], unmerged: [] }), "r").includes("by hand"));
  assert.ok(B.mergeStopReport(state({ merged: [m("T-1")] }), "r").includes("not merged: none"));
  assert.ok(B.mergeStopReport(state({ merged: [m("T-1", "")] }), "r").includes("(no commit)"));
});

test("a stop after a deploy or a live test failure says no PR was reverted and that the repo is held", () => {
  const text = B.verifyStopReport(state({ done: [m("T-1")], merged: [m("T-2")], unmerged: ["T-3 u"] }), "live test failed", "cf unhold miracare");
  assert.deepEqual(text.split("\n"), [
    "merge-batch miracare stopped after merging a chunk: live test failed",
    "merged and deployed in earlier chunks: T-1 https://github.com/acme/app/pull/1 (012345678)",
    "merged in this chunk (all [skip ci]; no PR was reverted: the failure does not say which of them broke it): T-2 https://github.com/acme/app/pull/2 (012345678)",
    "not merged: T-3 u",
    "miracare is on hold: new tasks wait until `cf unhold miracare`. Find the culprit and revert it (or all of the chunk) by hand.",
  ]);
  assert.ok(B.verifyStopReport(state(), "r", "c").includes("not merged: none"));
});

test("the hold's reason names the failure and the chunk, and is cut at 1500 characters", () => {
  assert.equal(B.holdReason("deploy a.yml failed", [m("T-1")]), "merge-batch: deploy a.yml failed; merged in the chunk: T-1 https://github.com/acme/app/pull/1 (012345678)");
  assert.ok(B.holdReason("x".repeat(3000), []).length <= 1500);
});

test("a finished batch lists each chunk's PRs, what was dispatched and the live test", () => {
  assert.deepEqual(B.finishReport("miracare", [
    { prs: [m("T-1"), m("T-2")], deployed: ["a.yml", "b.yml"], live: "passed" },
    { prs: [m("T-3")], deployed: [], live: "none (postMerge.command is not set)" },
  ]).split("\n"), [
    "merge-batch miracare: 3 PRs merged in 2 chunks",
    "chunk 1: T-1 https://github.com/acme/app/pull/1 (012345678), T-2 https://github.com/acme/app/pull/2 (012345678); deployed: a.yml, b.yml; live test: passed",
    "chunk 2: T-3 https://github.com/acme/app/pull/3 (012345678); deployed: nothing to dispatch; live test: none (postMerge.command is not set)",
  ]);
  assert.ok(B.finishReport("r", [{ prs: [m("T-1")], deployed: [], live: "passed" }]).startsWith("merge-batch r: 1 PRs merged in 1 chunk\n"));
});

test("the dispatch command is gh's, on the base branch", () => {
  assert.equal(B.dispatchCommand("storefront.yml", "main"), "gh workflow run storefront.yml --ref main");
});
