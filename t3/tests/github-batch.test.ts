// What `cf merge-batch` (L82) asks of the real GitHub adapter beyond the pipeline's calls: a PR's title, body and files, a squash merge
// with a message, a workflow dispatch and the list of a workflow's runs. The two reads run over what `gh` printed (the recordings
// change-view and change-files); the writes (a merge, a dispatch) only go to GitHub, so they are checked against the arguments
// `gh pr merge --help` and `gh workflow run --help` document (gh 2.106.0), and run live only in the operator's first batch.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createGitHub, type GhRun, type GhRunner } from "../workflows/lib/ports/github.ts";
import { Fx, NO_SCHEMAS, bareEngine } from "./fakes/engine.ts";
import { fixture } from "./fakes/gh-fixtures.ts";

const PR = { project: "/repos/app", url: "https://github.com/Konstantin-Babushkin/code-factory/pull/87" };
const ok = (stdout: string): GhRun => ({ code: 0, stdout, stderr: "" });
const fail = (stderr: string): GhRun => ({ code: 1, stdout: "", stderr });

const setup = (answer: (args: ReadonlyArray<string>) => GhRun) => {
  const calls: string[][] = [];
  const gh: GhRunner = async (args, cwd) => {
    calls.push([cwd, ...args]);
    return answer(args);
  };
  const effects = { act: () => new Fx(async () => {}), waitForChecks: () => new Fx(async () => null) };
  return { calls, port: createGitHub({ policy, effects, engine: bareEngine().engine, schemas: NO_SCHEMAS, gh, pause: async () => {} }) };
};
const reading = (view: string, files: string) => (args: ReadonlyArray<string>): GhRun => (args[0] === "api" ? ok(files) : ok(view));

test("a PR's change is its number, title, body, state, base and every path it touches (the recorded PR renames a file: both names), over what gh printed", async () => {
  const s = setup(reading(fixture("change-view.json"), fixture("change-files.json")));
  const read = await s.port.readChange(PR);
  assert.ok(read.kind === "read");
  assert.equal(read.change.number, 87);
  assert.equal(read.change.state, "closed");
  assert.equal(read.change.isDraft, false);
  assert.equal(read.change.baseRef, "main");
  assert.equal(read.change.headRef, "revert-86-cf/T-0126-no-cf-command-creates-the-t3-project-for");
  assert.equal(read.change.body, "Reverts Konstantin-Babushkin/code-factory#86");
  assert.match(read.change.title, /^Revert "T-0126:/);
  assert.deepEqual(read.change.files, [
    "Makefile", "docs/HOW_TO_DEVELOP.md", "docs/guides/t3-workflows.md", "docs/tech_debt/active/2026-11-26-cf-init-creates-t3-project.md",
    "docs/tech_debt/resolved/2026-11-26-cf-init-creates-t3-project.md", "t3/bin/cf.py", "tests/test_cf_init.py", "tests/test_infra_entrypoint_deploy.py",
  ]);
  assert.deepEqual(s.calls.map((c) => c.slice(0, 3)).sort(), [["/repos/app", "api", "--paginate"], ["/repos/app", "pr", "view"]].sort());
  assert.deepEqual(s.calls.find((c) => c[1] === "api")?.slice(1), ["api", "--paginate", "--slurp", "repos/Konstantin-Babushkin/code-factory/pulls/87/files?per_page=100"]);
  assert.ok(s.calls.some((c) => c.includes("number,title,body,state,isDraft,baseRefName,headRefName")));
});

test("a renamed file counts under its old and its new path, a path listed on two pages once, and a draft is a draft", async () => {
  const pages = JSON.stringify([[{ filename: "new/a.py", previous_filename: "old/a.py" }, { filename: "b.py" }], [{ filename: "b.py" }, { filename: "c.py" }]]);
  const view = JSON.stringify({ number: 4, title: "t", body: null, state: "OPEN", isDraft: true, baseRefName: "main", headRefName: "cf/T-4-x" });
  const read = await setup(reading(view, pages)).port.readChange(PR);
  assert.ok(read.kind === "read");
  assert.deepEqual(read.change.files, ["new/a.py", "old/a.py", "b.py", "c.py"]);
  assert.equal(read.change.isDraft, true);
  assert.equal(read.change.body, "");
  assert.equal(read.change.state, "open");
});

test("a change that cannot be read says why: not found, a failed call, an answer that is not what gh prints, a URL that is not a PR", async () => {
  const good = fixture("change-view.json");
  const files = fixture("change-files.json");
  assert.deepEqual(await setup(() => fail("no pull requests found for branch x")).port.readChange(PR), { kind: "not-found" });
  assert.deepEqual(await setup((a) => (a[0] === "api" ? fail("Could not resolve to a PullRequest with the number of 87.") : ok(good))).port.readChange(PR), { kind: "not-found" });
  const failedView = await setup((a) => (a[0] === "api" ? ok(files) : fail("HTTP 502"))).port.readChange(PR);
  assert.deepEqual(failedView, { kind: "failed", reason: "gh pr view failed (exit 1): HTTP 502" });
  const failedFiles = await setup((a) => (a[0] === "api" ? fail("rate limited") : ok(good))).port.readChange(PR);
  assert.deepEqual(failedFiles, { kind: "failed", reason: "gh api files failed (exit 1): rate limited" });
  assert.match(String((await setup(reading("[]", files)).port.readChange(PR) as { reason: string }).reason), /gh pr view gave an unreadable answer/);
  assert.match(String((await setup(reading(JSON.stringify({ state: "OPEN" }), files)).port.readChange(PR) as { reason: string }).reason), /unreadable answer/);
  assert.match(String((await setup(reading(good, "{}")).port.readChange(PR) as { reason: string }).reason), /gh api gave an unreadable answer/);
  assert.match(String((await setup(reading(good, "[1]")).port.readChange(PR) as { reason: string }).reason), /gh api gave an unreadable answer/);
  assert.deepEqual(await setup(() => ok("")).port.readChange({ project: "/p", url: "https://example.com/x" }), { kind: "failed", reason: "not a pull request URL: https://example.com/x" });
});

test("a squash merge with a message is `gh pr merge <url> --squash --subject --body` from the project, and a refusal is data", async () => {
  const merged = setup(() => ok(""));
  assert.deepEqual(await merged.port.mergeWithMessage(PR, "squash", { subject: "T-1: x (#9)", body: "why\n\n[skip ci]" }), { kind: "merged" });
  assert.deepEqual(merged.calls, [["/repos/app", "pr", "merge", PR.url, "--squash", "--subject", "T-1: x (#9)", "--body", "why\n\n[skip ci]"]]);
  const viaCommit = setup(() => ok(""));
  await viaCommit.port.mergeWithMessage(PR, "merge", { subject: "Merge pull request #9 from a/b", body: "t\n\n[skip ci]" });
  assert.deepEqual(viaCommit.calls[0]?.slice(4, 6), ["--merge", "--subject"]);

  const refused = await setup(() => fail("Pull request is not mergeable: the merge commit cannot be cleanly created")).port.mergeWithMessage(PR, "squash", { subject: "s", body: "b" });
  assert.deepEqual(refused, { kind: "refused", reason: "gh pr merge failed (exit 1): Pull request is not mergeable: the merge commit cannot be cleanly created" });
});

test("a dispatch is `gh workflow run <file> --ref <ref>` from the project; a refusal is a failure with GitHub's words", async () => {
  const sent = setup(() => ok("✓ Created workflow_dispatch event for side-backend.yml at main\n"));
  assert.deepEqual(await sent.port.dispatchWorkflow("/repos/app", "side-backend.yml", "main"), { kind: "dispatched" });
  assert.deepEqual(sent.calls, [["/repos/app", "workflow", "run", "side-backend.yml", "--ref", "main"]]);
  const refused = await setup(() => fail("HTTP 422: Workflow does not have 'workflow_dispatch' trigger")).port.dispatchWorkflow("/repos/app", "ci.yml", "main");
  assert.deepEqual(refused, { kind: "failed", reason: "gh workflow run failed (exit 1): HTTP 422: Workflow does not have 'workflow_dispatch' trigger" });
});

test("the runs of a workflow are the dispatched ones on the ref, with their id, status, conclusion and URL", async () => {
  const list = JSON.stringify([
    { databaseId: 22, status: "completed", conclusion: "success", url: "https://github.com/a/b/actions/runs/22" },
    { databaseId: 21, status: "in_progress", conclusion: "", url: "https://github.com/a/b/actions/runs/21" },
    { status: "queued" },
  ]);
  const s = setup(() => ok(list));
  const read = await s.port.listWorkflowRuns("/repos/app", "side-backend.yml", "main");
  assert.deepEqual(read, {
    kind: "read",
    runs: [
      { id: 22, status: "completed", conclusion: "success", url: "https://github.com/a/b/actions/runs/22" },
      { id: 21, status: "in_progress", conclusion: "", url: "https://github.com/a/b/actions/runs/21" },
      { id: 0, status: "queued", conclusion: "", url: "" },
    ],
  });
  assert.deepEqual(s.calls, [["/repos/app", "run", "list", "--workflow", "side-backend.yml", "--branch", "main", "--event", "workflow_dispatch", "--limit", "20", "--json", "databaseId,status,conclusion,url"]]);
  assert.deepEqual(await setup(() => ok("[]")).port.listWorkflowRuns("/p", "w.yml", "main"), { kind: "read", runs: [] });
});

test("a run list that cannot be read says why: a failed call, an answer that is not a list", async () => {
  assert.deepEqual(await setup(() => fail("HTTP 404: workflow ci.yml not found on the default branch")).port.listWorkflowRuns("/p", "ci.yml", "main"),
    { kind: "failed", reason: "gh run list failed (exit 1): HTTP 404: workflow ci.yml not found on the default branch" });
  assert.deepEqual(await setup(() => fail("no pull requests found")).port.listWorkflowRuns("/p", "ci.yml", "main"), { kind: "not-found" });
  const odd = await setup(() => ok("{}")).port.listWorkflowRuns("/p", "ci.yml", "main");
  assert.match(String((odd as { reason: string }).reason), /gh run list gave an unreadable answer/);
});
