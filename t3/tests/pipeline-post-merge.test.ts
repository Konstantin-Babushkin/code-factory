// Scenarios of the cf@7 post-merge live check (L61 task 4) on the fake engine, the fake git, GitHub and product runtime. Each one
// scripts the outside world and asserts only what is observable: what the fake daemon, git and GitHub saw, the run result and the
// hold in the store. The real Docker lifecycle and a real revert after a human merge are the operator's live test on `spike`.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Cfg } from "../workflows/lib/pipeline.ts";
import type { LiveReport } from "../workflows/lib/policy.ts";
import { runtimeProjectName } from "../workflows/lib/policy.ts";
import { BLOCK, type FakeEngine } from "./fakes/engine.ts";
import { answer, baseConfig, done, failedAgent, livePassed, loadPrompts, passed, runScenario, RUN_ID, yoloConfig, type ScenarioOptions, type ScenarioResult } from "./fakes/scenario.ts";
import { MERGE_SHA, PLANTED_SECRET, SCENARIO_INSTANCE, webModel, type FakeWorld } from "./fakes/world.ts";

const block = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };
const yoloRuntime: Cfg = { ...yoloConfig, runtime: block };
const humanRuntime: Cfg = { ...baseConfig, runtime: block };
const PRE = runtimeProjectName(SCENARIO_INSTANCE, "pre", RUN_ID)!;
const POST = runtimeProjectName(SCENARIO_INSTANCE, "post", RUN_ID)!;
const HOLD = "cf/hold/app";
const LOCK = "cf/runtime-lock/app";
const PR = "https://github.com/acme/app/pull/7";
const FIXED_PORT = { publishedPorts: [{ hostPort: "8080", containerPort: 8080, protocol: "tcp" }] };

type Hold = { since: string; reason: string; pr: string | null; revertPr: string | null; runId: string | null };
type RunResult = { pr: string; outcome: string; changes: number; commit?: string };

const run = (over: ScenarioOptions = {}): Promise<ScenarioResult> => runScenario({ version: 7, config: yoloRuntime, ...over });
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const holdOf = (r: ScenarioResult): Hold | undefined => r.engine.store.get(HOLD) as Hold | undefined;
const resultOf = (r: ScenarioResult): RunResult => r.outcome.result as RunResult;
const postEvents = (r: ScenarioResult): string[] => r.world.runtime.events.filter((e) => e.endsWith(POST));
const journalOf = <T>(r: ScenarioResult, step: string): T => r.engine.journal.find((j) => j.name === step)!.value as T;
const everythingCfWrote = (r: ScenarioResult): string => JSON.stringify([
  r.engine.journal.filter((j) => j.kind === "step"), r.engine.agentCalls.map((c) => c.brief), r.world.prs.map((p) => p.body), r.engine.logs,
  r.engine.store.get(HOLD) ?? null, r.outcome.reason ?? null,
]);
const worktreesUnderLiveRoot = async (r: ScenarioResult): Promise<string[]> =>
  (await r.world.fakeGit.listWorktrees("/repos/app")).map((w) => w.path).filter((p) => r.world.liveRoot !== null && p.startsWith(`${r.world.liveRoot}/`));
const withReport = (over: Partial<LiveReport>): ScenarioOptions => ({ agents: [[/^live-check$/, () => done({ ...livePassed, ...over })]] });
const leftBehind = async (r: ScenarioResult): Promise<void> => {
  assert.deepEqual(r.world.runtime.projects(), [], "no stack is left on the daemon");
  assert.deepEqual(await worktreesUnderLiveRoot(r), [], "the merged base's worktree is removed");
};

// The three ways a run learns its PR is merged. Each is the same check on the same base.
const paths: ReadonlyArray<readonly [string, ScenarioOptions]> = [
  ["the YOLO merge", {}],
  ["a person's merge answer at the human gate", { config: humanRuntime, asks: [[/^human-/, () => answer("merge")]] }],
  ["a merge the YOLO checks wait finds on GitHub", { setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; } }],
  ["a merge the human gate's poll finds on GitHub", { config: humanRuntime, asks: [[/^human-/, () => null]], setup: (w) => { w.github.polls = [{ state: "merged", changesRequested: null }]; } }],
];

for (const [path, options] of paths) {
  test(`${path}: the product is checked on the recorded base tip, ends "merged, live check passed", and nothing is left`, async () => {
    const r = await run(options);
    assert.equal(r.outcome.status, "completed");
    assert.equal(resultOf(r).outcome, "merged, live check passed");
    assert.equal(resultOf(r).pr, PR);
    assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
    await leftBehind(r);
    const base = journalOf<{ outcome: string; tip: string; mergeCommit: string; dir: string }>(r, "pm-base");
    assert.deepEqual([base.outcome, base.tip, base.mergeCommit], ["ready", MERGE_SHA, MERGE_SHA]);
    assert.ok(base.dir.startsWith(`${r.world.liveRoot}/cf-post-`), base.dir);
    assert.deepEqual(r.world.runtime.starts.filter((s) => s.project === POST), [{ project: POST, projectDir: base.dir }]);
    const call = r.engine.agentCalls.find((c) => c.name === "live-check")!;
    assert.equal(call.options.workspace?.baseRef, MERGE_SHA);
    assert.ok(!call.brief.includes("{{"), "every placeholder of the prompt is filled");
    assert.equal(call.options.model?.model, "claude-opus-5-5", "the reviewer's model");
    for (const part of [`commit \`${MERGE_SHA}\``, PR, "- the thing works", "The service under test (web) answers requests and is healthy", `Compose project: \`${POST}\``, "- web: web:8080", "listening on 8080", "Never open an env file"]) {
      assert.ok(call.brief.includes(part), `${part} in the brief`);
    }
    const n = names(r);
    for (const [before, after] of [["pm-base", "pm-plan"], ["pm-plan", "pm-start"], ["pm-start", "live-check"], ["live-check", "pm-stop"], ["pm-stop", "pm-drop"]]) {
      assert.ok(n.indexOf(before) >= 0 && n.indexOf(before) < n.indexOf(after), `${before} before ${after}: ${n.join(" ")}`);
    }
    assert.ok(!n.includes("yolo-live") && !n.includes("pm-command"));
    assert.equal(holdOf(r), undefined);
    assert.equal(r.world.reverts().length, 0);
  });
}

test("the check runs on the tip of the base as it is when the check starts, not on the merge commit", async () => {
  let landed = "";
  const r = await run({ setup: (w) => { landed = w.fakeGit.landOnBase("main"); } });
  assert.equal(r.outcome.status, "completed");
  const base = journalOf<{ tip: string; mergeCommit: string }>(r, "pm-base");
  assert.deepEqual([base.tip, base.mergeCommit], [landed, MERGE_SHA]);
  assert.notEqual(landed, MERGE_SHA);
  assert.ok(r.engine.agentCalls.find((c) => c.name === "live-check")!.brief.includes(`commit \`${landed}\``));
  assert.equal(r.engine.agentCalls.find((c) => c.name === "live-check")!.options.workspace?.baseRef, landed);
});

test("the post-merge command runs first, in the worktree of the base, and a pass goes on to the stack", async () => {
  const r = await run({ config: { ...yoloRuntime, postMerge: { command: "scripts/live-check", timeoutMinutes: 12 } } });
  assert.equal(resultOf(r).outcome, "merged, live check passed");
  const base = journalOf<{ dir: string }>(r, "pm-base");
  assert.deepEqual(r.world.postCommandRuns, [{ dir: base.dir, command: "scripts/live-check", timeoutMinutes: 12 }]);
  assert.equal(r.world.liveRuns.length, 0, "the old live test of the temp dir did not run");
  assert.ok(names(r).indexOf("pm-command") < names(r).indexOf("pm-plan"));
});

// ---------- broken: a revert PR and the hold ----------

const assertReverted = async (r: ScenarioResult, why: RegExp): Promise<void> => {
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^live check failed: https:\/\/github\.com\/acme\/app\/pull\/7 merged, revert PR https:\/\/github\.com\/acme\/app\/pull\/8, app on hold \(cf unhold app\)$/);
  assert.equal(r.world.reverts().length, 1);
  const revert = r.world.reverts()[0]!;
  assert.equal(revert.state, "open", "the workflow never merges the revert PR");
  assert.deepEqual(r.world.github.mergeAttempts, [PR]);
  assert.ok(!r.world.github.acts.some((a) => a.startsWith("merge") && a.includes(revert.url)));
  const hold = holdOf(r)!;
  assert.match(hold.reason, why);
  assert.match(hold.reason, /^live check failed after merging https:\/\/github\.com\/acme\/app\/pull\/7: /);
  assert.deepEqual([hold.pr, hold.revertPr, hold.runId], [PR, revert.url, RUN_ID]);
  await leftBehind(r);
};

test("the agent reports a baseline check that is not met: one revert PR, the hold set, the run stopped", async () => {
  const r = await run(withReport({ baseline: [{ check: "login works", met: false, evidence: "POST /login returned 401" }] }));
  await assertReverted(r, /baseline check not met: login works: POST \/login returned 401/);
  assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
  assert.ok(names(r).indexOf("pm-stop") < names(r).indexOf("pm-revert"), "the stack is stopped before anything else is done");
});

test("a change that is not live, and a user-visible criterion that is not met, are broken too", async () => {
  await assertReverted(await run(withReport({ isLive: { met: false, evidence: "GET /thing 404" } })), /the change is not live on the merged base: GET \/thing 404/);
  await assertReverted(
    await run(withReport({ criteria: [{ criterion: "the thing works", isUserVisible: true, met: false, evidence: "500" }] })),
    /criterion not met: the thing works: 500/,
  );
});

test("a failed post-merge command: revert PR and hold, and the stack is never started", async () => {
  const r = await run({
    config: { ...yoloRuntime, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } },
    setup: (w) => { w.postCommands = [{ ok: false, head: "", tail: "step 1\nstep 2\nstep 3\nboom" }]; },
  });
  await assertReverted(r, /the post-merge command failed \(scripts\/live-check\): step 2 \| step 3 \| boom/);
  assert.deepEqual(postEvents(r), []);
  assert.ok(!names(r).includes("pm-start") && !names(r).includes("pm-plan"));
  assert.ok(!r.engine.agentCalls.some((c) => c.name === "live-check"));
});

for (const [name, up, why] of [
  ["fails to start", "fails", /does not start on the merged base: docker compose up exited 1/],
  ["times out", "times-out", /does not start in time/],
] as const) {
  test(`a stack that ${name} on the merged base: revert PR and hold, no agent`, async () => {
    let starts = 0;
    const r = await run({ runtime: { up: () => (++starts === 1 ? "ok" : up) } });
    await assertReverted(r, why);
    assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
    assert.ok(!r.engine.agentCalls.some((c) => c.name === "live-check"));
  });
}

test("when GitHub cannot revert, the revert PR is made with git, and it is still not merged", async () => {
  const r = await run({ ...withReport({ isLive: { met: false, evidence: "gone" } }), setup: (w) => { w.github.isRevertAvailable = false; } });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.world.reverts().length, 1);
  assert.equal(r.world.reverts()[0]!.head, "cf/T-0900-revert");
  assert.equal(holdOf(r)!.revertPr, r.world.reverts()[0]!.url);
  assert.equal(r.world.reverts()[0]!.state, "open");
  assert.deepEqual(r.world.github.mergeAttempts, [PR]);
});

test("a revert that cannot be made at all still sets the hold and says so", async () => {
  const r = await run({ ...withReport({ isLive: { met: false, evidence: "gone" } }), setup: (w) => { w.github.isRevertAvailable = false; w.github.isRevertByGitBroken = true; } });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /merged, revert PR not opened \(open one by hand\), app on hold/);
  assert.equal(holdOf(r)!.revertPr, null);
});

// ---------- cannot judge: the hold, no revert PR, never a pass ----------

const assertNotJudged = async (r: ScenarioResult, why: RegExp): Promise<void> => {
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^live check could not judge: https:\/\/github\.com\/acme\/app\/pull\/7 merged, no revert PR opened, app on hold \(cf unhold app\): /);
  assert.match(r.outcome.reason ?? "", why);
  assert.equal(r.world.reverts().length, 0, "nothing shows the base is broken: no revert PR");
  assert.equal(r.world.prs.filter((p) => p.isRevert).length, 0);
  const hold = holdOf(r)!;
  assert.match(hold.reason, /^live check could not judge the base after merging https:\/\/github\.com\/acme\/app\/pull\/7: /);
  assert.match(hold.reason, why);
  assert.deepEqual([hold.pr, hold.revertPr, hold.runId], [PR, null, RUN_ID]);
  assert.ok(!names(r).some((n) => n.startsWith("pm-revert")));
  await leftBehind(r);
};

test("no CF_LIVE_ROOT: held, no revert PR, nothing started", async () => {
  const r = await run({ setup: (w) => { w.liveRoot = null; } });
  await assertNotJudged(r, /CF_LIVE_ROOT is not set/);
  assert.deepEqual(postEvents(r), []);
});

test("the runtime goes away after the merge: held, no revert PR", async () => {
  let world: FakeWorld | null = null;
  const r = await run({
    setup: (w) => { world = w; },
    agents: [[/^accept-1-1$/, () => { world!.runtime.setDocker("no-daemon"); return done(passed); }]],
  });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^live check could not judge: .*a docker daemon that answers is missing/);
  assert.equal(r.world.reverts().length, 0);
  assert.match(holdOf(r)!.reason, /cannot be used \(unavailable\)/);
  assert.deepEqual(postEvents(r), []);
  assert.ok(!names(r).includes("pm-start"));
});

test("the runtime refuses the merged base's start (bind mounts the host daemon cannot see): held, no revert PR, nothing running", async () => {
  const r = await run({ runtime: { model: (p) => webModel(p, p.includes("-post-") ? { bindSources: ["/srv/data"] } : {}) } });
  await assertNotJudged(r, /cannot be used \(refused\): project directory .* is not under a host-visible root/);
  assert.deepEqual(postEvents(r), [], "the daemon never started it");
  assert.ok(names(r).includes("pm-start") && names(r).includes("pm-stop"), "the stop step still ran");
  assert.ok(!r.engine.agentCalls.some((c) => c.name === "live-check"));
});

test("a failed post-merge command beats an unavailable runtime: the command runs first, so the base is broken, not unjudged", async () => {
  let world: FakeWorld | null = null;
  const r = await run({
    config: { ...yoloRuntime, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } },
    setup: (w) => { world = w; w.postCommands = [{ ok: false, head: "", tail: "boom" }]; },
    agents: [[/^accept-1-1$/, () => { world!.runtime.setDocker("no-daemon"); return done(passed); }]],
  });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^live check failed: .* revert PR https:\/\/github\.com\/acme\/app\/pull\/8, app on hold/);
  assert.match(holdOf(r)!.reason, /the post-merge command failed \(scripts\/live-check\): boom/);
  assert.equal(r.world.reverts().length, 1);
  assert.ok(!names(r).includes("pm-plan"), "the runtime was never asked");
});

test("a merge commit that is not on the base (the base was rewritten): held, no revert PR, not a pass", async () => {
  const r = await run({ setup: (w) => { w.fakeGit.rewriteBase("main"); } });
  await assertNotJudged(r, /is not an ancestor of the tip/);
  assert.deepEqual(postEvents(r), []);
  assert.ok(!names(r).includes("pm-plan"));
});

test("a PR GitHub gives no merge commit for: held, no revert PR", async () => {
  const r = await run({ setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; w.github.noMergeCommit = true; } });
  await assertNotJudged(r, /GitHub reports no merge commit/);
});

test("a merge commit GitHub sets a moment late: the check waits, tries again and passes", async () => {
  const r = await run({ setup: (w) => { w.github.hiddenMergeCommitReads = 2; } });
  assert.equal(resultOf(r).outcome, "merged, live check passed");
  assert.equal(journalOf<{ outcome: string }>(r, "pm-base").outcome, "ready");
  assert.deepEqual(r.world.pauses, [10, 10]);
  assert.equal(holdOf(r), undefined);
  assert.equal(r.world.reverts().length, 0);
  const retryLines = r.engine.logs.filter((l) => l.includes("base try "));
  assert.equal(retryLines.length, 2);
  assert.ok(retryLines.every((l) => l.includes(RUN_ID) && l.includes(PR) && l.includes("GitHub reports no merge commit")), retryLines.join("\n"));
});

test("a fetch that does not see the merge yet: the check waits, fetches again and passes", async () => {
  const r = await run({ setup: (w) => { w.fakeGit.lagBase("main", 2); } });
  assert.equal(resultOf(r).outcome, "merged, live check passed");
  assert.deepEqual(r.world.pauses, [10, 10]);
  assert.deepEqual([journalOf<{ outcome: string }>(r, "pm-base").outcome], ["ready"]);
});

test("a merge commit that never shows up: bounded tries, then held as before, not a pass", async () => {
  const r = await run({ setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; w.github.noMergeCommit = true; } });
  await assertNotJudged(r, /GitHub reports no merge commit/);
  assert.deepEqual(r.world.pauses, [10, 10, 10, 10, 10]);
  const rewritten = await run({ setup: (w) => { w.fakeGit.rewriteBase("main"); } });
  await assertNotJudged(rewritten, /is not an ancestor of the tip/);
  assert.equal(rewritten.world.pauses.length, 5);
});

test("a host problem is final at once: no wait, no second try", async () => {
  const noRoot = await run({ setup: (w) => { w.liveRoot = null; } });
  assert.deepEqual(noRoot.world.pauses, []);
  const noWorktree = await run({ setup: (w) => { w.fakeGit.addWorktreeAtFailure = "fatal: no space left on device"; } });
  await assertNotJudged(noWorktree, /worktree-failed.*no space left on device/);
  assert.deepEqual(noWorktree.world.pauses, []);
});

test("a worktree that cannot be made: held, no revert PR, nothing started", async () => {
  const r = await run({ setup: (w) => { w.fakeGit.addWorktreeAtFailure = "fatal: no space left on device"; } });
  await assertNotJudged(r, /worktree-failed.*no space left on device/);
  assert.deepEqual(postEvents(r), []);
});

test("the live-check agent errors or times out: held, no revert PR, the stack is stopped and nobody is asked", async () => {
  for (const reason of ["boom", "timed out after 1 hour"]) {
    const r = await run({ agents: [[/^live-check$/, () => failedAgent(reason)]] });
    await assertNotJudged(r, new RegExp(`the live-check agent did not report: ${reason}`));
    assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
    assert.equal(r.engine.asked.filter((a) => a.name.startsWith("live-check")).length, 0);
  }
});

test("a report that leaves a criterion, a baseline check or the evidence out is not a pass", async () => {
  await assertNotJudged(await run(withReport({ criteria: [] })), /0 of 1 acceptance criteria reported/);
  await assertNotJudged(await run(withReport({ baseline: [] })), /0 of 1 baseline checks reported/);
  await assertNotJudged(await run(withReport({ isLive: { met: true, evidence: "" } })), /an item has no evidence/);
});

test("a baseline written by the developer is what the agent is asked to check, and each sentence must be reported", async () => {
  const config = { ...yoloConfig, runtime: { ...block, baseline: ["login works", "the export button downloads a file"] } };
  const r = await run({ config });
  assert.equal(r.outcome.status, "stopped", "the default report holds one baseline entry only");
  assert.match(r.outcome.reason ?? "", /1 of 2 baseline checks reported/);
  const brief = r.engine.agentCalls.find((c) => c.name === "live-check")!.brief;
  assert.match(brief, /- login works\n- the export button downloads a file/);
  assert.ok(!brief.includes("answers requests and is healthy"));
});

// ---------- replay, cancel, lock, redaction, logs ----------

test("a crash after the stack was started and journaled, then replay: one start, one stop, no second stack", async () => {
  const r = await run({ crash: { at: "pm-start", when: "after-journal" } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.outcome.restarts, 1);
  assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
  assert.equal(r.engine.agentCalls.filter((c) => c.name === "live-check").length, 1);
  await leftBehind(r);
});

test("a replay does not say a journaled outcome again: one line per base, plan, start, agent, stop, drop and verdict", async () => {
  const sayings = (r: ScenarioResult): string[] => r.engine.logs.filter((l) => l.includes(" post-merge (")).map((l) => l.split("): ")[1]!);
  const once = sayings(await run());
  assert.deepEqual(once.map((l) => l.split(/[ ;:]/)[0]), ["base", "plan", "start", "agent", "stopped", "worktree", "verdict"]);
  for (const at of ["pm-base", "pm-plan", "pm-start", "pm-stop", "pm-drop"]) {
    const r = await run({ crash: { at, when: "after-journal" } });
    assert.equal(r.outcome.status, "completed", at);
    assert.equal(r.outcome.restarts, 1, at);
    assert.deepEqual(sayings(r), once, at);
  }
});

test("a crash while the start was in flight: it runs again under the same project name and the stack is stopped once", async () => {
  const r = await run({ crash: { at: "pm-start", when: "after-effect" } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(postEvents(r), [`start:${POST}`, `start:${POST}`, `stop:${POST}`]);
  await leftBehind(r);
});

test("a crash after the revert PR was opened (and after it was found), then replay: one revert PR, one hold", async () => {
  for (const at of ["pm-revert", "pm-revert-find"]) {
    const r = await run({ ...withReport({ isLive: { met: false, evidence: "gone" } }), crash: { at, when: "after-journal" } });
    assert.equal(r.outcome.status, "stopped");
    assert.equal(r.outcome.restarts, 1);
    assert.equal(r.world.reverts().length, 1, at);
    assert.equal(holdOf(r)!.revertPr, r.world.reverts()[0]!.url);
    assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
    assert.equal(r.engine.agentCalls.filter((c) => c.name === "live-check").length, 1);
  }
});

test("a crash after the merged base's worktree was made, then replay: the check goes on from the journal", async () => {
  const r = await run({ crash: { at: "pm-base", when: "after-journal" } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
  await leftBehind(r);
});

test("a cancel while the live-check agent works: the stack is stopped and the worktree removed by the end hook", async () => {
  const r = await run({ agents: [[/^live-check$/, () => BLOCK]], cancelWhenBlocked: true });
  assert.equal(r.outcome.status, "cancelled");
  assert.equal(r.outcome.waitingOn, "live-check");
  assert.ok(!names(r).includes("pm-stop"), "the run never reached its own stop step");
  assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
  assert.equal(holdOf(r), undefined);
  assert.equal(r.world.reverts().length, 0);
  await leftBehind(r);
});

test("an error in a step after the worktree was made leaves nothing behind either", async () => {
  const r = await run({ asks: [], agents: [[/^live-check$/, () => { throw new Error("the fake engine blew up"); }]] });
  assert.equal(r.outcome.status, "failed");
  await leftBehind(r);
});

test("a setup that cannot run beside another takes the runtime lock for the merged base too, and gives it back", async () => {
  const r = await run({ runtime: { model: (p) => webModel(p, FIXED_PORT) } });
  assert.equal(r.outcome.status, "completed");
  assert.ok(names(r).includes("rt-lock-pm-1"));
  assert.equal(r.engine.store.get(LOCK), "");
  assert.deepEqual(r.world.runtime.events, [`start:${PRE}`, `stop:${PRE}`, `start:${POST}`, `stop:${POST}`]);
});

test("the post-merge check waits for the lock a live run took meanwhile, and starts nothing before it has it", async () => {
  let engine: FakeEngine | null = null;
  const r = await run({
    runtime: { model: (p) => webModel(p, FIXED_PORT) },
    setup: (_w, e) => { engine = e; e.otherRuns.push({ id: "run:first", status: "running", tags: [] }); },
    agents: [[/^accept-1-1$/, () => { engine!.store.set(LOCK, "run:first"); return done(passed); }]],
  });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "rt-lock-pm-1/wait");
  assert.equal(r.engine.waitCalls.find((w) => w.name === "rt-lock-pm-1/wait")?.channel, "cf-runtime-lock");
  assert.deepEqual(postEvents(r), []);
  assert.equal(r.engine.store.get(LOCK), "run:first");
});

test("a planted secret in the logs and in the agent's own report reaches no step result, brief, log line, hold or stop reason", async () => {
  const leak = `token ${PLANTED_SECRET}`;
  const r = await run(withReport({
    baseline: [{ check: `login with ${leak}`, met: false, evidence: `got ${leak} back` }],
    criteria: [{ criterion: "the thing works", isUserVisible: true, met: true, evidence: leak }],
  }));
  assert.equal(r.outcome.status, "stopped");
  assert.match(holdOf(r)!.reason, /got token \[redacted\] back/);
  assert.ok(!everythingCfWrote(r).includes(PLANTED_SECRET));
  assert.ok(r.engine.agentCalls.find((c) => c.name === "live-check")!.brief.includes("starting with token [redacted]"));
});

test("every branch of the check logs a line with the run id, the PR, the SHA and the project name", async () => {
  const r = await run();
  const at = `T-0900 post-merge (run ${RUN_ID}, PR ${PR}, sha ${MERGE_SHA}, project ${POST}): `;
  const lines = r.engine.logs.filter((l) => l.includes(" post-merge ("));
  assert.deepEqual(lines.map((l) => l.replace(/^T-0900 post-merge \(run [^,]+, PR [^,]+, sha [^,]+, project [^)]+\): /, "")), [
    `base ready; merge commit ${MERGE_SHA}`, "plan ready", "start started", "agent done", "stopped", "worktree removed", "verdict pass",
  ].map((l) => l));
  assert.ok(lines.slice(1).every((l) => l.startsWith(at)), lines.join("\n"));
  assert.ok(lines[0]!.startsWith(`T-0900 post-merge (run ${RUN_ID}, PR ${PR}, sha ${MERGE_SHA}, project -): `), lines[0]);
});

test("the log line of a broken base says why", async () => {
  const r = await run(withReport({ isLive: { met: false, evidence: "gone" } }));
  assert.ok(r.engine.logs.some((l) => l.includes(" post-merge (") && l.endsWith("verdict broken: the change is not live on the merged base: gone")), r.engine.logs.join("\n"));
});

test("a human who closes the PR, or a PR closed on GitHub, is not merged and gets no check", async () => {
  const closed = await run({ config: humanRuntime, asks: [[/^human-/, () => answer("close", "no")]] });
  assert.equal(closed.outcome.status, "stopped");
  assert.ok(!names(closed).some((n) => n.startsWith("pm-")));
  assert.deepEqual(postEvents(closed), []);
});

test("a YOLO run whose checks are still pending goes to the human gate, and the person's merge is then checked", async () => {
  const r = await run({ setup: (w) => { w.github.standings = [null]; }, asks: [[/^human-/, () => answer("merge")]] });
  assert.equal(r.outcome.status, "completed");
  assert.equal(resultOf(r).outcome, "merged, live check passed");
  assert.deepEqual(postEvents(r), [`start:${POST}`, `stop:${POST}`]);
});

test("the live-check prompt holds every rule of the acceptance agent for the running product", () => {
  const rulesOf = (text: string): string[] => {
    const start = text.indexOf("Rules for the running product, all of them:");
    return text.slice(start).split("\n\n")[0]!.split("\n").slice(1).join("\n").split(/\n(?=- )/);
  };
  const prompts = loadPrompts();
  const acceptance = rulesOf(prompts["acceptance-runtime"]!);
  const live = rulesOf(prompts["live-check"]!);
  assert.ok(acceptance.length >= 5, "the rules were found");
  for (const rule of acceptance) assert.ok(live.includes(rule), `the live-check prompt lacks: ${rule}`);
});
