// `cf merge-batch` (L82) on the fake engine, the fake GitHub and a small git double: what the run merges, in which order, what it
// dispatches and waits for, and where it stops. Each scenario scripts the outside world and asserts only what is observable: the
// merge messages GitHub got, the dispatches, the order of it all, the hold in the store and the run's outcome.
import assert from "node:assert/strict";
import { test } from "node:test";

import { createMergeBatch, type BatchPayload, type BatchConfig, type BatchSchemas, type LiveResult } from "../workflows/lib/merge-batch.ts";
import * as B from "../workflows/lib/merge-batch-plan.ts";
import * as policy from "../workflows/lib/policy.ts";
import type { Sch } from "../workflows/lib/ports/engine.ts";
import type { FileList, FileText, GitStep } from "../workflows/lib/ports/git.ts";
import type { WorkflowRunInfo } from "../workflows/lib/ports/github.ts";
import { BLOCK, FakeClock, FakeEngine, type RunOutcome } from "./fakes/engine.ts";
import { FakeGitHub, type FakePr, type FakePrState } from "./fakes/github.ts";

const REPO_URL = "https://github.com/acme/app";
const WORKFLOWS = ".github/workflows";

const SIDE = "on:\n  push:\n    branches: [main]\n    paths:\n      - 'side_backend/**'\n  workflow_dispatch:\n";
const STORE = "on:\n  push:\n    paths: ['storefront/**']\n  workflow_dispatch:\n";
const CI = "on:\n  push:\n  pull_request:\n";

type Task = { readonly id: string; readonly title: string; readonly files: ReadonlyArray<string>; readonly state?: FakePrState; readonly body?: string };

type World = {
  readonly github: FakeGitHub;
  readonly engine: FakeEngine;
  readonly clock: FakeClock;
  readonly events: string[];
  readonly lives: string[];
  readonly prs: FakePr[];
  readonly workflowFiles: Map<string, string>;
  fetchFailure: string | null;
  listFailure: string | null;
  failListsAfter: number;
  liveResult: LiveResult;
  run: (over?: Partial<BatchPayload>, config?: Partial<BatchConfig>) => Promise<RunOutcome>;
};

const run = (id: number, status: string, conclusion = ""): WorkflowRunInfo => ({ id, status, conclusion, url: `https://github.com/acme/app/actions/runs/${id}` });
const DEPLOYED: ReadonlyArray<WorkflowRunInfo> = [run(1, "completed", "success")];
const NEW_RUN_OK = [run(2, "completed", "success"), ...DEPLOYED];

const world = (tasks: ReadonlyArray<Task>, files: Record<string, string> = { "side-backend.yml": SIDE, "storefront.yml": STORE }): World => {
  const clock = new FakeClock();
  const github = new FakeGitHub(clock, REPO_URL);
  const engine = new FakeEngine({ agent: () => BLOCK, ask: () => BLOCK, wait: () => BLOCK }, github, clock);
  github.attach(engine.engine, engine.pullRequests);
  const events: string[] = [];
  const lives: string[] = [];
  const prs = tasks.map((t) => {
    const pr = github.newPr(policy.branchFor(t.id, t.title), `${t.id}: ${t.title}`, t.body ?? `body of ${t.id}`, false, t.state ?? "open");
    github.changedFiles.set(pr.url, t.files);
    return pr;
  });
  const w: World = {
    github, engine, clock, events, lives, prs, workflowFiles: new Map(Object.entries(files).map(([f, text]) => [`${WORKFLOWS}/${f}`, text])),
    fetchFailure: null, listFailure: null, failListsAfter: Infinity, liveResult: { ok: true, head: "abc", tail: "" },
    run: async () => { throw new Error("replaced below"); },
  };
  const merge = github.mergeWithMessage.bind(github);
  github.mergeWithMessage = async (ref, method, message) => {
    const result = await merge(ref, method, message);
    events.push(`${result.kind === "merged" ? "merge" : "refused"} ${ref.url.split("/").pop()}`);
    return result;
  };
  const dispatch = github.dispatchWorkflow.bind(github);
  github.dispatchWorkflow = async (project, file, ref) => {
    events.push(`dispatch ${file}`);
    return dispatch(project, file, ref);
  };
  let lists = 0;
  const git = {
    fetchBase: async (): Promise<GitStep> => (w.fetchFailure === null ? { ok: true } : { ok: false, reason: w.fetchFailure }),
    listFiles: async (_dir: string, ref: string, path: string): Promise<FileList> => {
      if (w.listFailure !== null || ++lists > w.failListsAfter) return { ok: false, reason: w.listFailure ?? "git is gone" };
      assert.equal(ref, "origin/main");
      return { ok: true, files: [...w.workflowFiles.keys()].filter((f) => f.startsWith(`${path}/`)).sort() };
    },
    showFile: async (_dir: string, _ref: string, path: string): Promise<FileText> => {
      const text = w.workflowFiles.get(path);
      return text === undefined ? { ok: false, reason: `no ${path}` } : { ok: true, text };
    },
  };
  const NO_SCHEMA = {} as Sch<never>;
  const schemas = Object.fromEntries(["boolean", "void", "strings", "gathered", "merge", "deployPlan", "dispatched", "deployState", "live", "hold"].map((k) => [k, NO_SCHEMA])) as unknown as BatchSchemas;
  const batch = createMergeBatch({
    engine: engine.engine, schemas, policy, plan: B, github, git,
    live: async (a) => {
      events.push("live");
      lives.push(`${a.runId} ${a.command} ${a.timeoutMinutes}`);
      return w.liveResult;
    },
    clock,
  });
  const config = (over: Partial<BatchConfig>): BatchConfig =>
    ({ project: "/repos/app", baseRef: "main", mergeMethod: "squash", postMerge: { command: "make live", timeoutMinutes: 20 }, ...over });
  w.run = (over = {}, cfg = {}) =>
    engine.runWorkflow("run-1", () => batch.body({ repo: "app", tasks: tasks.map((t) => ({ id: t.id, title: t.title })), size: 10, config: config(cfg), ...over }, { id: "run-1" }), function* () {});
  return w;
};

const T1: Task = { id: "T-1", title: "backend fix", files: ["side_backend/app.py"] };
const T2: Task = { id: "T-2", title: "store page", files: ["storefront/page.ts"] };
const T3: Task = { id: "T-3", title: "docs", files: ["README.md"] };
const HOLD = "cf/hold/app";
type Hold = { since: string; reason: string; pr: string | null; revertPr: string | null; runId: string | null };
const holdOf = (w: World): Hold | undefined => w.engine.store.get(HOLD) as Hold | undefined;
const names = (w: World): string[] => w.engine.journal.map((j) => j.name);
const reasonOf = (r: RunOutcome): string => {
  assert.equal(r.status, "stopped", JSON.stringify(r));
  return r.reason ?? "";
};
// What a person reads after `cf show`: the lines of a stop.
const linesOf = (r: RunOutcome): string[] => reasonOf(r).split("\n");

// ---------- the happy path ----------

test("two chunks: every PR is merged with the marker in the given order, each chunk deploys once after its last merge, then its live test", async () => {
  const w = world([T1, T2, T3]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.github.workflowRuns.set("storefront.yml", [DEPLOYED, NEW_RUN_OK]);

  const r = await w.run({ size: 2 });

  assert.equal(r.status, "completed");
  assert.deepEqual(w.events, ["merge 7", "merge 8", "dispatch side-backend.yml", "dispatch storefront.yml", "live", "merge 9", "live"]);
  assert.deepEqual(w.github.dispatches, ["side-backend.yml@main", "storefront.yml@main"], "chunk 2 (docs only) dispatches nothing");
  assert.deepEqual(w.github.messageMerges.map((m) => m.subject), ["T-1: backend fix (#7)", "T-2: store page (#8)", "T-3: docs (#9)"]);
  assert.ok(w.github.messageMerges.every((m) => m.body.endsWith("\n\n[skip ci]")), "every PR carries the marker, the last of the chunk too");
  assert.equal(w.github.messageMerges[0]!.body, "body of T-1\n\n[skip ci]");
  assert.ok(w.github.messageMerges.every((m) => m.method === "squash"));
  assert.deepEqual(w.lives, ["run-1c1 make live 20", "run-1c2 make live 20"]);
  assert.deepEqual(w.github.acts, [], "no act through T3.pullRequests: nothing is readied, merged or reverted");
  assert.equal(holdOf(w), undefined);
  assert.equal(w.engine.runTitle, "merge-batch app: T-1 T-2 T-3");
  assert.deepEqual(w.engine.runTags, ["cf-merge-batch", "app", "T-1", "T-2", "T-3"]);
  assert.deepEqual((r.result as string).split("\n"), [
    "merge-batch app: 3 PRs merged in 2 chunks",
    `chunk 1: T-1 ${REPO_URL}/pull/7 (012345678), T-2 ${REPO_URL}/pull/8 (012345678); deployed: side-backend.yml, storefront.yml; live test: passed`,
    `chunk 2: T-3 ${REPO_URL}/pull/9 (012345678); deployed: nothing to dispatch; live test: passed`,
  ]);
});

test("with mergeMethod merge each PR is merged as a merge commit whose message carries the marker", async () => {
  const w = world([T3]);
  const r = await w.run({}, { mergeMethod: "merge" });
  assert.equal(r.status, "completed", JSON.stringify(r));
  assert.deepEqual(w.github.messageMerges.map((m) => [m.method, m.subject, m.body]), [["merge", `Merge pull request #7 from acme/${w.prs[0]!.head}`, "T-3: docs\n\n[skip ci]"]]);
});

test("the plan is logged, with the marker on every PR, before the first merge", async () => {
  const w = world([T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  await w.run();
  assert.ok(w.engine.logs.some((l) => l.includes("chunk 1/1: 1 PR, all merged with [skip ci]")), w.engine.logs.join("\n"));
  assert.ok(w.engine.logs.some((l) => l.includes("merged T-1") && l.includes("with [skip ci], chunk 1")));
});

test("the deploy wait looks once a minute until the dispatched run has finished, and only then the live test runs", async () => {
  const w = world([T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, [...DEPLOYED, run(2, "queued")], [...DEPLOYED, run(2, "in_progress")], NEW_RUN_OK]);
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.deepEqual(names(w).filter((n) => n.startsWith("deploy-")), ["deploy-plan-1", "deploy-poll-1-1-1", "deploy-wait-1-1", "deploy-poll-1-1-2", "deploy-wait-1-2", "deploy-poll-1-1-3"]);
  assert.deepEqual(w.engine.sleeps.filter((s) => s.name.startsWith("deploy-wait")).map((s) => s.duration), ["1 minute", "1 minute"]);
  assert.deepEqual(w.events, ["merge 7", "dispatch side-backend.yml", "live"]);
});

test("a run list that cannot be read counts as not finished yet, not as a failure", async () => {
  const w = world([T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, () => DEPLOYED, NEW_RUN_OK]);
  const original = w.github.listWorkflowRuns.bind(w.github);
  let calls = 0;
  w.github.listWorkflowRuns = async (...args) => (++calls === 2 ? { kind: "failed", reason: "gh is down" } : original(...args));
  const r = await w.run();
  assert.equal(r.status, "completed", JSON.stringify(r));
  assert.deepEqual(names(w).filter((n) => n.startsWith("deploy-poll")), ["deploy-poll-1-1-1", "deploy-poll-1-1-2", "deploy-poll-1-1-3"]);
});

test("workflows dispatched together are polled together: one wait a minute for all of them", async () => {
  const w = world([T1, T2]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.github.workflowRuns.set("storefront.yml", [DEPLOYED, [...DEPLOYED, run(2, "in_progress")], NEW_RUN_OK]);
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.deepEqual(names(w).filter((n) => n.startsWith("deploy-")), [
    "deploy-plan-1", "deploy-poll-1-1-1", "deploy-poll-1-2-1", "deploy-wait-1-1", "deploy-poll-1-2-2",
  ]);
});

test("a docs-only chunk dispatches nothing and its live test still runs on the merged base", async () => {
  const w = world([T3]);
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.deepEqual(w.events, ["merge 7", "live"]);
  assert.deepEqual(w.github.dispatches, []);
});

test("with no postMerge command there is no live test and the result says so", async () => {
  const w = world([T3]);
  const r = await w.run({}, { postMerge: { command: null } });
  assert.equal(r.status, "completed");
  assert.deepEqual(w.events, ["merge 7"]);
  assert.ok((r.result as string).includes("live test: none (postMerge.command is not set)"));
  assert.ok(!names(w).some((n) => n.startsWith("live-")));
});

test("a draft PR is marked ready and settles two minutes before its checks are waited on", async () => {
  const w = world([{ ...T3, state: "draft" }]);
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.deepEqual(w.github.acts, ["ready https://github.com/acme/app/pull/7"]);
  assert.deepEqual(names(w).slice(0, 6), ["hold-check", "plan", "ready-1-1", "settle-1-1", "checks-1-1", "merge-1-1"]);
  assert.deepEqual(w.engine.sleeps[0], { name: "settle-1-1", duration: "2 minutes" });
});

test("a PR that is ready already is not marked and does not wait", async () => {
  const w = world([T3]);
  await w.run();
  assert.deepEqual(names(w).slice(0, 4), ["hold-check", "plan", "checks-1-1", "merge-1-1"]);
});

test("a workflow whose job is gated on the push event is dispatched and the run warns that it will not run it", async () => {
  const w = world([T2], { "storefront.yml": `${STORE}jobs:\n  build:\n    if: github.event_name == 'push'\n` });
  w.github.workflowRuns.set("storefront.yml", [DEPLOYED, NEW_RUN_OK]);
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.ok(w.engine.logs.some((l) => l.includes("WARNING storefront.yml has a job gated on github.event_name == 'push'")));
});

test("an ignored workflow that starts on the push is not dispatched and does not refuse the batch", async () => {
  const w = world([T1], { "side-backend.yml": SIDE, "ci.yml": CI });
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  const r = await w.run({}, { mergeBatch: { ignoreWorkflows: ["ci.yml"] } });
  assert.equal(r.status, "completed");
  assert.deepEqual(w.github.dispatches, ["side-backend.yml@main"]);
});

// ---------- a PR that does not merge ----------

const OTHER_BRANCH_CONFLICT = (w: World, pr: FakePr): void => {
  pr.mergeability = "conflicting";
  pr.mergeStatus = "dirty";
  w.github.messageRefusals = ["Pull request is not mergeable: the merge commit cannot be cleanly created"];
};

test("a PR that conflicts mid-chunk stops the batch: merged and unmerged are listed, the merged ones are said NOT to be deployed, nothing is dispatched or tested", async () => {
  const w = world([T1, T2, T3]);
  w.github.messageRefusals = [];
  const merge = w.github.mergeWithMessage.bind(w.github);
  w.github.mergeWithMessage = async (ref, method, message) => {
    if (ref.url.endsWith("/8")) OTHER_BRANCH_CONFLICT(w, w.prs[1]!);
    return merge(ref, method, message);
  };

  const r = await w.run();

  const lines = linesOf(r);
  assert.match(lines[0]!, new RegExp(`^merge-batch app stopped: T-2 ${REPO_URL}/pull/8 did not merge \\(conflict\\): Pull request is not mergeable`));
  assert.equal(lines[1], "merged and deployed in earlier chunks: none");
  assert.match(lines[2]!, new RegExp(`^merged in this chunk and NOT deployed \\(\\[skip ci\\], no workflow dispatched, no live test run\\): T-1 ${REPO_URL}/pull/7 \\(`));
  assert.equal(lines[3], `not merged: T-2 ${REPO_URL}/pull/8, T-3 ${REPO_URL}/pull/9`);
  assert.equal(lines[4], "to deploy what is merged, by hand: gh workflow run side-backend.yml --ref main");
  assert.match(lines[5]!, /does not continue by itself/);
  assert.deepEqual(w.github.dispatches, []);
  assert.deepEqual(w.lives, []);
  assert.equal(holdOf(w), undefined, "nothing is known to be broken: no hold");
  assert.equal(w.prs[2]!.state, "open", "the PR after the failure is not touched");
  assert.equal(w.prs[0]!.state, "merged");
});

test("a merge GitHub refuses for another reason (branch protection) is a failure with its text", async () => {
  const w = world([T1, T3]);
  w.github.messageRefusals = ["Pull request is not mergeable: base branch policy prohibits the merge"];
  const r = await w.run();
  assert.match(reasonOf(r), /T-1 .* did not merge \(failed\): Pull request is not mergeable: base branch policy prohibits the merge/);
  assert.match(linesOf(r)[3]!, /^not merged: T-1 .*, T-3 /);
  assert.equal(linesOf(r).some((l) => l.includes("by hand")), false, "nothing merged, so nothing to deploy by hand");
});

test("a failure in a later chunk reports the earlier chunk as merged and deployed", async () => {
  const w = world([T1, T2, T3]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.github.workflowRuns.set("storefront.yml", [DEPLOYED, NEW_RUN_OK]);
  w.github.messageRefusals = [];
  const merge = w.github.mergeWithMessage.bind(w.github);
  w.github.mergeWithMessage = async (ref, method, message) => {
    if (ref.url.endsWith("/9")) w.github.messageRefusals = ["Pull request is not mergeable: no"];
    return merge(ref, method, message);
  };
  const r = await w.run({ size: 1 }, {});
  const lines = linesOf(r);
  assert.match(lines[1]!, /^merged and deployed in earlier chunks: T-1 /);
  assert.ok(lines[1]!.includes("T-2"), lines[1]);
  assert.match(lines[2]!, /NOT deployed .*: none$/);
  assert.equal(lines[3], `not merged: T-3 ${REPO_URL}/pull/9`);
});

test("failing checks stop the batch before that PR is merged", async () => {
  const w = world([T1, T3]);
  w.github.standings = [{ state: "OPEN", checks: "passing" }, { state: "OPEN", checks: "failing" }];
  const r = await w.run();
  assert.match(linesOf(r)[0]!, new RegExp(`T-3 ${REPO_URL}/pull/8: checks are failing`));
  assert.equal(w.prs[1]!.state, "open");
  assert.equal(linesOf(r)[3], `not merged: T-3 ${REPO_URL}/pull/8`);
});

test("checks that are still pending after the wait, or a wait that timed out, stop the batch", async () => {
  for (const standing of [{ state: "OPEN", checks: "pending" }, null]) {
    const w = world([T3]);
    w.github.standings = [standing];
    const r = await w.run();
    assert.match(reasonOf(r), /T-3 .*: checks did not finish within 30 minutes/);
    assert.deepEqual(w.github.messageMerges, []);
  }
});

test("a PR closed on GitHub stops the batch, and one merged by someone else says it carries no marker", async () => {
  const closed = world([T1, T3]);
  closed.github.standings = [{ state: "CLOSED", checks: "none" }];
  assert.match(reasonOf(await closed.run()), /T-1 .*: PR closed on GitHub/);

  const merged = world([T1, T3]);
  merged.github.standings = [{ state: "MERGED", checks: "none" }];
  const r = await merged.run();
  assert.match(linesOf(r)[0]!, /T-1 .* was merged by someone else while the batch ran, without \[skip ci\]/);
  assert.equal(linesOf(r)[3], `not merged: T-3 ${REPO_URL}/pull/8`, "the PR someone else merged is not listed as unmerged");
});

test("the checks of a PR are waited on 30 minutes, under a step named for its chunk and place", async () => {
  const w = world([T3, T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  await w.run({ size: 1 });
  assert.deepEqual(names(w).filter((n) => n.startsWith("checks-")), ["checks-1-1", "checks-2-1"]);
});

test("a PR that cannot be read at merge time, or has closed since, is a failed merge", async () => {
  const gone = world([T3]);
  let reads = 0;
  const read = gone.github.readChange.bind(gone.github);
  gone.github.readChange = async (ref) => (++reads === 1 ? read(ref) : { kind: "not-found" });
  assert.match(reasonOf(await gone.run()), /did not merge \(failed\): could not read the PR: pull request not found/);

  const closed = world([T3]);
  const readClosed = closed.github.readChange.bind(closed.github);
  let calls = 0;
  closed.github.readChange = async (ref) => {
    const res = await readClosed(ref);
    return ++calls > 1 && res.kind === "read" ? { kind: "read", change: { ...res.change, state: "closed" } } : res;
  };
  assert.match(reasonOf(await closed.run()), /did not merge \(failed\): the PR is closed/);
});

test("a refused merge that turns out to be merged already (a race) counts as merged", async () => {
  const w = world([T3]);
  const merge = w.github.mergeWithMessage.bind(w.github);
  w.github.mergeWithMessage = async (ref, method, message) => {
    await merge(ref, method, message);
    return { kind: "refused", reason: "Pull request is already merged" };
  };
  const r = await w.run();
  assert.equal(r.status, "completed", JSON.stringify(r));
});

test("a merged PR whose merge commit GitHub does not show yet is merged with no commit", async () => {
  const w = world([T3]);
  w.github.noMergeCommit = false;
  const merge = w.github.mergeWithMessage.bind(w.github);
  w.github.mergeWithMessage = async (ref, method, message) => {
    const out = await merge(ref, method, message);
    w.prs[0]!.mergeCommit = null;
    return out;
  };
  const r = await w.run();
  assert.equal(r.status, "completed");
  assert.ok((r.result as string).includes("(no commit)"));
});

// ---------- the deploy and the live test ----------

test("a failed deploy holds the repo, names every PR of the chunk, reverts nothing and runs no live test", async () => {
  const w = world([T1, T2]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, [run(2, "completed", "failure"), ...DEPLOYED]]);
  w.github.workflowRuns.set("storefront.yml", [DEPLOYED, [run(3, "in_progress"), ...DEPLOYED]]);

  const r = await w.run();

  assert.match(reasonOf(r), /^merge-batch app stopped after merging a chunk: deploy side-backend\.yml failed: run https:\/\/github\.com\/acme\/app\/actions\/runs\/2 ended failure/);
  assert.match(reasonOf(r), /no PR was reverted/);
  assert.match(reasonOf(r), /app is on hold: new tasks wait until `cf unhold app`/);
  const hold = holdOf(w)!;
  assert.equal(hold.pr, `${REPO_URL}/pull/8`);
  assert.equal(hold.revertPr, null);
  assert.equal(hold.runId, "run-1");
  assert.equal(hold.since, "2026-11-27T10:00:00.000Z");
  assert.match(hold.reason, /^merge-batch: deploy side-backend\.yml failed: .*; merged in the chunk: T-1 .*, T-2 /);
  assert.deepEqual(w.lives, []);
  assert.deepEqual(w.github.acts, []);
  assert.equal(w.github.prs.filter((p) => p.isRevert).length, 0);
});

test("a deploy that does not finish within the wait holds the repo", async () => {
  const w = world([T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, () => [run(2, "in_progress"), ...DEPLOYED]]);
  const r = await w.run({}, { mergeBatch: { deployTimeoutMinutes: 3 } });
  assert.match(reasonOf(r), /side-backend\.yml did not finish within 3 minutes/);
  assert.equal(holdOf(w)?.pr, `${REPO_URL}/pull/7`);
  assert.deepEqual(names(w).filter((n) => n.startsWith("deploy-poll")), ["deploy-poll-1-1-1", "deploy-poll-1-1-2", "deploy-poll-1-1-3"]);
  assert.deepEqual(w.lives, []);
});

test("a dispatch that fails holds the repo, and so does a run list that cannot be read before it", async () => {
  const refused = world([T1]);
  refused.github.dispatchFailures = ["HTTP 422: Workflow does not have 'workflow_dispatch' trigger"];
  assert.match(reasonOf(await refused.run()), /dispatch of side-backend\.yml failed: .*workflow_dispatch/);
  assert.ok(holdOf(refused));

  const unlisted = world([T1]);
  unlisted.github.listWorkflowRuns = async () => ({ kind: "failed", reason: "no network" });
  assert.match(reasonOf(await unlisted.run()), /could not list the runs of side-backend\.yml: no network/);
  assert.deepEqual(unlisted.github.dispatches, [], "nothing is dispatched without knowing the runs before it");
  assert.ok(holdOf(unlisted));
});

test("a live test that fails after the deploy holds the repo; no PR is reverted; the failure says which test", async () => {
  const w = world([T1, T3]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.liveResult = { ok: false, head: "abc", tail: "line 1\nline 2\nline 3\nboom: health check 500\n" };

  const r = await w.run();

  assert.match(reasonOf(r), /live test failed after the deploy of chunk 1 \(make live\): line 2 \| line 3 \| boom: health check 500/);
  assert.deepEqual(w.events, ["merge 7", "merge 8", "dispatch side-backend.yml", "live"]);
  assert.equal(holdOf(w)?.pr, `${REPO_URL}/pull/8`);
  assert.match(holdOf(w)!.reason, /live test failed after the deploy of chunk 1/);
  assert.deepEqual(w.github.acts, []);
  assert.equal(w.github.prs.filter((p) => p.isRevert).length, 0);
  assert.equal(linesOf(r).find((l) => l.startsWith("not merged:")), "not merged: none");
});

test("a failed chunk leaves the later chunks unmerged and says so", async () => {
  const w = world([T1, T3]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.liveResult = { ok: false, head: "", tail: "red" };
  const r = await w.run({ size: 1 });
  assert.equal(linesOf(r).find((l) => l.startsWith("not merged:")), `not merged: T-3 ${REPO_URL}/pull/8`);
  assert.equal(w.prs[1]!.state, "open");
});

test("a chunk that changed a workflow so it can no longer be dispatched stops after its merges, NOT deployed, and does not hold", async () => {
  const w = world([T1, T3]);
  w.failListsAfter = 1;
  const r = await w.run();
  assert.match(reasonOf(r), /the chunk cannot be deployed: listing \.github\/workflows at origin\/main failed: git is gone/);
  assert.match(linesOf(r)[2]!, /NOT deployed/);
  assert.equal(holdOf(w), undefined);
  assert.deepEqual(w.github.dispatches, []);
});

// ---------- refused before anything is merged ----------

const refusedWith = async (w: World, why: RegExp, over: Partial<BatchPayload> = {}, config: Partial<BatchConfig> = {}): Promise<void> => {
  const r = await w.run(over, config);
  assert.match(reasonOf(r), why);
  assert.match(reasonOf(r), /^refused, nothing merged: /);
  assert.deepEqual(w.github.messageMerges, [], "nothing was merged");
  assert.deepEqual(w.github.dispatches, []);
  assert.deepEqual(w.github.acts, []);
  assert.equal(holdOf(w), undefined);
};

test("a held repo refuses the batch before it reads anything", async () => {
  const w = world([T1]);
  w.engine.store.set(HOLD, { since: "s", reason: "live test failed", pr: null, revertPr: null, runId: null });
  const r = await w.run();
  assert.equal(reasonOf(r), "app is on hold: nothing merged (cf unhold app first)");
  assert.deepEqual(names(w), ["hold-check"]);
});

test("the config refusals: a runtime repo, a merge method that cannot carry the marker", async () => {
  await refusedWith(world([T1]), /runtime\.enabled is on/, {}, { runtime: { enabled: true } });
  await refusedWith(world([T1]), /mergeMethod is rebase/, {}, { mergeMethod: "rebase" });
});

test("a task listed twice, a task with no PR, and a PR that is not open or targets another branch are refused", async () => {
  await refusedWith(world([T1]), /task listed twice: T-1/, { tasks: [{ id: "T-1", title: T1.title }, { id: "T-1", title: T1.title }] });

  const missing = world([T1]);
  await refusedWith(missing, /T-9: no PR for branch cf\/T-9-no-pr/, { tasks: [{ id: "T-9", title: "no pr" }, { id: "T-1", title: T1.title }] });

  const states = world([{ ...T1, state: "merged" }, { ...T2, state: "closed" }]);
  await refusedWith(states, /T-1: .*\/pull\/7 is merged, not open; T-2: .*\/pull\/8 is closed, not open/);

  const base = world([T1]);
  base.github.baseRef = "develop";
  await refusedWith(base, /T-1: .*\/pull\/7 targets develop, not main/);

});

test("a branch lookup that fails, and a PR that cannot be read, are named with GitHub's reason", async () => {
  const lookup = world([T1]);
  lookup.github.lookupFailure = "HTTP 502";
  await refusedWith(lookup, /T-1: no PR for branch cf\/T-1-backend-fix \(gh pr view failed \(exit 1\): HTTP 502\)/);

  const unreadable = world([T1]);
  unreadable.github.readChange = async () => ({ kind: "failed", reason: "gh api files failed (exit 1): rate limited" });
  await refusedWith(unreadable, /T-1: could not read .*\/pull\/7: gh api files failed \(exit 1\): rate limited/);
});

test("a PR with 3000 files has paths nobody knows, so it is refused", async () => {
  const w = world([T1]);
  w.github.changedFiles.set(w.prs[0]!.url, Array.from({ length: 3000 }, (_, i) => `f${i}`));
  await refusedWith(w, /lists 3000 files, GitHub shows at most 3000/);
});

test("a fetch that fails, a workflows directory that cannot be listed or read, are refused with the reason", async () => {
  const fetch = world([T1]);
  fetch.fetchFailure = "network down";
  await refusedWith(fetch, /fetch of main failed: network down/);

  const list = world([T1]);
  list.listFailure = "bad ref";
  await refusedWith(list, /listing \.github\/workflows at origin\/main failed: bad ref/);

  const show = world([T1]);
  show.workflowFiles.set(`${WORKFLOWS}/broken.yml`, "on: push\n");
  const original = show.workflowFiles.get.bind(show.workflowFiles);
  show.workflowFiles.get = (key: string) => (key.endsWith("broken.yml") ? undefined : original(key));
  await refusedWith(show, /reading \.github\/workflows\/broken\.yml at origin\/main failed: no \.github\/workflows\/broken\.yml/);
});

test("a workflow that starts on the push but cannot be dispatched, or whose triggers are unreadable, refuses the chunk before any merge", async () => {
  await refusedWith(world([T1], { "side-backend.yml": SIDE, "ci.yml": CI }), /chunk 1: ci\.yml starts on this chunk's push but has no workflow_dispatch trigger/);
  await refusedWith(world([T1], { "side-backend.yml": SIDE, "odd.yml": "name: x\n" }), /chunk 1: cannot read the triggers of odd\.yml \(no top-level `on:`\)/);
});

test("files that are not workflow files are not read, and a repo with no workflows dispatches nothing", async () => {
  const w = world([T1], {});
  w.workflowFiles.set(`${WORKFLOWS}/README.md`, "not a workflow");
  const r = await w.run();
  assert.equal(r.status, "completed", JSON.stringify(r));
  assert.deepEqual(w.github.dispatches, []);
});

// ---------- the dry run ----------

test("a dry run returns the plan and merges, dispatches and tests nothing", async () => {
  const w = world([T1, T2]);
  const r = await w.run({ isDryRun: true, size: 1 });
  assert.equal(r.status, "completed");
  const lines = (r.result as string).split("\n");
  assert.equal(lines[0], "merge-batch app: 2 PRs, size 1 -> 2 chunks, merged in the order given");
  assert.ok(lines.includes("  deploy after the last merge: gh workflow run side-backend.yml --ref main"));
  assert.ok(lines.includes("  deploy after the last merge: gh workflow run storefront.yml --ref main"));
  assert.ok(lines.includes("  live test after the deploy has finished: make live"));
  assert.deepEqual(names(w), ["hold-check", "plan"]);
  assert.deepEqual(w.events, []);
  assert.equal(w.engine.logs.length, 0);
});

test("a dry run that is refused stops with the plan and the refusal, or with the reason when there is no plan", async () => {
  const withPlan = world([T1], { "side-backend.yml": SIDE, "ci.yml": CI });
  const r = await withPlan.run({ isDryRun: true });
  assert.match(reasonOf(r), /chunk 1\/1: 1 PR[^\n]*\n[^]*REFUSED ci\.yml starts on this chunk's push/);

  const noPlan = world([T1]);
  assert.equal(reasonOf(await noPlan.run({ isDryRun: true }, { mergeMethod: "rebase" })).startsWith("refused, nothing would be merged: mergeMethod is rebase"), true);
});

// ---------- replay ----------

test("a restart after the merge happened but before it was journaled merges nothing twice", async () => {
  const w = world([T1, T3]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.engine.crash = { at: "merge-1-1", when: "after-effect" };
  const r = await w.run();
  assert.equal(r.status, "completed", JSON.stringify(r));
  assert.equal(r.restarts, 1);
  assert.equal(w.github.messageMerges.filter((m) => m.url.endsWith("/7")).length, 1, "GitHub got one merge of PR 7");
});

test("a restart after a dispatch was journaled does not dispatch again", async () => {
  const w = world([T1]);
  w.github.workflowRuns.set("side-backend.yml", [DEPLOYED, NEW_RUN_OK]);
  w.engine.crash = { at: "dispatch-1-1", when: "after-journal" };
  const r = await w.run();
  assert.equal(r.status, "completed", JSON.stringify(r));
  assert.deepEqual(w.github.dispatches, ["side-backend.yml@main"]);
});
