// Scenarios of the cf pipeline (cf@8) on the fake engine (docs/design/cf-ports.md 4a.2): each one scripts what the
// outside world answers and asserts only what is observable from outside: the run outcome, the pull requests, the
// hold, what a person was asked, what an agent was told. Never which function was called.
import assert from "node:assert/strict";
import { test } from "node:test";

import { yoloSettings } from "../workflows/lib/policy.ts";
import { budgetSettings, isBudgetOn } from "../workflows/lib/budget.ts";
import { createHost, EXAMPLE_REPOS_DIR } from "../workflows/lib/ports/host.ts";
import type { FakeEngine } from "./fakes/engine.ts";
import type { FakeWorld } from "./fakes/world.ts";
import {
  answer, approve, baseConfig, changes, done, failed, failedAgent, loadPrompts, plan, runScenario, spec, yoloConfig,
  type ScenarioResult,
} from "./fakes/scenario.ts";

const HOLD = "cf/hold/app";
const IMPLEMENTER_BRANCH = "refs/heads/cf/T-0900-the-task";
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const briefOf = (r: ScenarioResult, agent: string): string => r.engine.agentCalls.find((c) => c.name === agent)?.brief ?? "";
const agentNames = (r: ScenarioResult): string[] => r.engine.agentCalls.map((c) => c.name);
const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };

test("YOLO happy path: the PR is readied and merged once, slots and branches are released", async () => {
  const r = await runScenario({ config: yoloConfig });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged");
  assert.equal(r.world.prs.length, 1);
  assert.equal(r.world.merged().length, 1);
  assert.equal(r.world.merged()[0].mergeMethod, "squash");
  assert.deepEqual(r.engine.asked, []);
  assert.deepEqual(r.engine.store.get("cf/slots/app/running"), []);
  assert.deepEqual(r.world.cleaned.map((c) => c.branchPrefix), [IMPLEMENTER_BRANCH]);
});

test("YOLO with a post-merge command: a passing live test ends the run merged, no revert, no hold", async () => {
  const r = await runScenario({ config: withLive });
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged, live test passed");
  assert.deepEqual(r.world.liveRuns, [{ command: "scripts/live-check", timeoutMinutes: 30 }]);
  assert.equal(r.world.reverts().length, 0);
  assert.equal(r.engine.store.has(HOLD), false);
});

test("human gate: the draft PR stays unmerged until a person answers, and the run slot is given back", async () => {
  const r = await runScenario({ config: baseConfig });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.equal(r.world.prs[0].state, "draft");
  assert.deepEqual(r.engine.store.get("cf/slots/app/running"), []);
  assert.deepEqual(r.engine.store.get("cf/slots/app/reviewing"), ["run:test0000000000000001"]);
  assert.equal(r.engine.asked[0].title, "T-0900 The task: review the draft PR");
});

test("human gate: merge readies and merges the PR", async () => {
  const r = await runScenario({ config: baseConfig, asks: [[/^human-1$/, () => answer("merge")]] });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged");
  assert.equal(r.world.merged().length, 1);
});

test("human gate: close closes the PR and stops the run", async () => {
  const r = await runScenario({ config: baseConfig, asks: [[/^human-1$/, () => answer("close", "not needed")]] });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "closed by reviewer: not needed");
  assert.equal(r.world.prs[0].state, "closed");
});

test("human gate: a changes round sends the feedback to the implementer, re-verifies, pushes and asks again", async () => {
  const r = await runScenario({
    config: baseConfig,
    asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "rename the helper") : answer("merge"))]],
    setup: (w) => {
      w.github.commentsOnNewPrs = [
        { author: "alice", body: "please split the function", createdAt: "2026-11-27T11:00:00Z", path: null, line: null },
        { author: "bob", body: "rename this", createdAt: "2026-11-27T11:05:00Z", path: "src/a.ts", line: 3 },
      ];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { changes: number }).changes, 1);
  assert.match(briefOf(r, "fix-human-1"), /rename the helper/);
  assert.match(briefOf(r, "fix-human-1"), /alice: please split the function/);
  assert.match(briefOf(r, "fix-human-1"), /src\/a\.ts:3 bob: rename this/);
  assert.ok(names(r).includes("rebase-2-1-1"), "the fix is verified again in its own cycle");
  assert.equal(r.world.pushes.length, 2);
  assert.equal(r.world.merged().length, 1);
});

test("human gate: no answer polls GitHub, a PR merged elsewhere ends the run", async () => {
  const r = await runScenario({
    config: baseConfig, asks: [[/^human-/, () => null]], setup: (w) => { w.github.polls = [{ state: "merged", changesRequested: null }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged on GitHub");
});

test("human gate: a poll that cannot read the PR logs GitHub's reason and polls again; a later merge still ends the run", async () => {
  const denied = "gh pr view failed (exit 1): Resource not accessible by personal access token";
  const r = await runScenario({
    config: baseConfig, asks: [[/^human-/, () => null]],
    setup: (w) => { w.github.pollFailures = [denied]; w.github.polls = [{ state: "merged", changesRequested: null }]; },
  });
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged on GitHub");
  const line = r.engine.logs.find((l) => l.includes("pr-poll-1: could not read"));
  assert.ok(line?.endsWith(`state unknown until the next poll: ${denied}`), r.engine.logs.join("\n"));
});

test("human gate: no answer, a PR closed on GitHub stops the run", async () => {
  const r = await runScenario({
    config: baseConfig, asks: [[/^human-/, () => null]], setup: (w) => { w.github.polls = [{ state: "closed", changesRequested: null }]; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "PR closed on GitHub");
});

test("human gate: no answer, a GitHub review asking for changes becomes the feedback; then a person merges", async () => {
  const r = await runScenario({
    config: baseConfig,
    asks: [[/^human-/, (call) => (call === 0 ? null : answer("merge"))]],
    setup: (w) => { w.github.polls = [{ state: "open", changesRequested: "alice: split the function" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-human-1"), /GitHub review requested changes — alice: split the function/);
});

test("human gate: no answer and nothing to do keeps polling without a fix round", async () => {
  const r = await runScenario({ config: baseConfig, asks: [[/^human-/, (call) => (call < 2 ? null : answer("merge"))]] });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(agentNames(r).filter((n) => n.startsWith("fix")), []);
  assert.deepEqual(names(r).filter((n) => n.startsWith("pr-poll")), ["pr-poll-1", "pr-poll-2"]);
});

test("human gate: more change rounds than allowed stops the run", async () => {
  const r = await runScenario({ config: { ...baseConfig, maxHumanRounds: 1 }, asks: [[/^human-/, () => answer("changes", "again")]] });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "more than 1 change rounds");
});

test("review changes round: the implementer gets the issues, the second review approves", async () => {
  const r = await runScenario({ config: yoloConfig, agents: [[/^review-1-1$/, () => done(changes("missing test", "bad name"))]] });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-review-1-1"), /- missing test\n- bad name/);
  assert.ok(agentNames(r).indexOf("review-1-2") > agentNames(r).indexOf("fix-review-1-1"));
  assert.equal(r.world.merged().length, 1);
});

test("review cap reached: the run stops, the implementer's branch is kept and the reviewers' are removed", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxReviewRounds: 2 }, agents: [[/^review-/, () => done(changes("still wrong"))]],
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "review still requests changes after 2 rounds: still wrong");
  assert.equal(r.world.prs.length, 0);
  assert.deepEqual(r.world.cleaned.map((c) => c.branchPrefix), [`${IMPLEMENTER_BRANCH}--`]);
});

test("acceptance failing: the implementer is told which criterion failed, and a cap stops the run", async () => {
  const fixed = await runScenario({ config: yoloConfig, agents: [[/^accept-1-1$/, () => done(failed)]] });
  assert.equal(fixed.outcome.status, "completed");
  assert.match(briefOf(fixed, "fix-accept-1-1"), /the thing works — it did not/);
  const capped = await runScenario({ config: { ...yoloConfig, maxReviewRounds: 1 }, agents: [[/^accept-/, () => done(failed)]] });
  assert.equal(capped.outcome.reason, "acceptance still failing after 1 rounds");
});

test("a repo with acceptance off skips the acceptance agent", async () => {
  const r = await runScenario({ config: { ...yoloConfig, acceptance: false } });
  assert.equal(agentNames(r).some((n) => n.startsWith("accept")), false);
  assert.equal(r.world.merged().length, 1);
});

test("verify fix loop: a failing verify goes to the implementer with the output, then passes", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => { w.verifies = [{ ok: false, reason: "verify exit 2", head: "abc", tail: "FAIL test_x" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-check-1-1-1"), /verify exit 2\) at abc/);
  assert.match(briefOf(r, "fix-check-1-1-1"), /FAIL test_x/);
  assert.equal(r.world.verifyRuns.length, 2);
  assert.equal(r.world.verifyRuns[0].command, "make verify");
});

test("verify fix loop: a verify that never passes stops the run after the allowed fixes", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.verifies = [() => ({ ok: false, reason: "verify exit 2", head: "abc", tail: "x" })]; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "still failing after 2 fixes: verify exit 2");
  assert.equal(r.world.prs.length, 0);
});

test("e2e: a configured e2e command runs after verify and its failure goes to the implementer", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, e2eCommand: "make e2e" },
    setup: (w) => { w.e2es = [{ ok: false, reason: "e2e exit 1", head: "abc", tail: "boom" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.ok(names(r).includes("e2e-1-1-1") && names(r).includes("e2e-1-1-2"));
  assert.match(briefOf(r, "fix-check-1-1-1"), /e2e exit 1/);
});

test("rebase conflict: the implementer is told which files conflict, verify runs only after a clean rebase", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.rebases = [{ ok: false, onto: "deadbeef", detail: "src/a.ts" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-rebase-1-1-1"), /origin\/main \(deadbeef\) conflicts in:\n```\nsrc\/a\.ts\n```/);
  assert.equal(r.world.verifyRuns.length, 1);
});

test("rebase conflicts that never resolve stop the run", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.rebases = [() => ({ ok: false, onto: "deadbeef", detail: "src/a.ts" })]; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "still failing after 2 fixes: rebase conflicts src/a.ts");
});

test("YOLO checks failing: the implementer gets the failing checks, then the PR merges", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.github.standings = [{ state: "OPEN", checks: "failing" }, { state: "OPEN", checks: "passing" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-checks-1"), /ci \/ build \(failing\) https:\/\/ci\.example\/build/);
  assert.equal(r.world.pushes.length, 2);
  assert.equal(r.world.merged().length, 1);
});

test("YOLO checks that keep failing stop the run after the allowed rounds", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxReviewRounds: 1 }, setup: (w) => { w.github.standings = [() => ({ state: "OPEN", checks: "failing" })]; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "checks still failing after 1 fix rounds");
  assert.equal(r.world.merged().length, 0);
});

test("YOLO checks still pending after the wait fall back to the human gate", async () => {
  const r = await runScenario({ config: yoloConfig, setup: (w) => { w.github.standings = [null]; } });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.equal(r.world.merged().length, 0);
});

test("YOLO: a PR closed on GitHub stops the run, a PR merged on GitHub ends it", async () => {
  const closed = await runScenario({ config: yoloConfig, setup: (w) => { w.github.standings = [{ state: "CLOSED", checks: "none" }]; } });
  assert.equal(closed.outcome.status, "stopped");
  assert.equal(closed.outcome.reason, "PR closed on GitHub");
  const merged = await runScenario({ config: yoloConfig, setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; } });
  assert.equal((merged.outcome.result as { outcome: string }).outcome, "merged on GitHub");
  assert.equal(merged.world.github.mergeAttempts.length, 0);
});

test("YOLO: a merge GitHub refuses for another reason goes to a person with the refusal shown", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.github.refusals = ["Required status check is expected"]; w.github.mergeStates = [{ mergeability: "mergeable", mergeStatus: "blocked" }]; },
  });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.equal(r.world.merged().length, 0);
  assert.equal(r.world.prs[0].state, "open");
});

test("YOLO: a merge refused because the PR was merged meanwhile ends the run merged", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.github.refusals = ["Pull request is already merged"]; w.github.mergeStates = [{ state: "merged", mergeability: "unknown", mergeStatus: "unknown" }]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged");
});

test("YOLO: a merge that conflicts every time stops after the allowed fix rounds", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxReviewRounds: 1 },
    setup: (w) => {
      w.github.refusals = ["merge conflicts", "merge conflicts", "merge conflicts"];
      w.github.mergeStates = [() => ({ mergeability: "conflicting", mergeStatus: "dirty" })];
    },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "merge still conflicts after 1 fix rounds: merge conflicts");
});

test("revert after a failed live test: a revert PR is opened, the repo is put on hold, the run stops", async () => {
  const r = await runScenario({
    config: withLive, setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "line1\nline2\nboom" }]; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^live test failed: https:\/\/github\.com\/acme\/app\/pull\/7 merged, revert PR https:\/\/github\.com\/acme\/app\/pull\/8, app on hold/);
  assert.equal(r.world.merged().length, 1);
  assert.equal(r.world.reverts().length, 1);
  const hold = r.engine.store.get(HOLD) as { reason: string; pr: string; revertPr: string; runId: string };
  assert.match(hold.reason, /live test failed after merging .*\(scripts\/live-check\): line1 \| line2 \| boom/);
  assert.equal(hold.pr, r.world.prs[0].url);
  assert.equal(hold.revertPr, r.world.reverts()[0].url);
  assert.equal(hold.runId, "run:test0000000000000001");
});

test("revert after a failed live test: when GitHub cannot revert, the revert PR is made with git", async () => {
  const r = await runScenario({
    config: withLive,
    setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "boom" }]; w.github.isRevertAvailable = false; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.world.reverts().length, 1);
  assert.equal(r.world.reverts()[0].head, "cf/T-0900-revert");
  assert.ok(r.engine.store.has(HOLD));
});

test("hold: a held repo keeps the run from starting until the hold is cleared", async () => {
  const held = await runScenario({
    config: yoloConfig,
    setup: (_w, e) => { e.store.set(HOLD, { since: "t", reason: "live test failed", pr: null, revertPr: null, runId: null }); },
  });
  assert.equal(held.outcome.status, "waiting");
  assert.equal(held.outcome.waitingOn, "hold-check-1/wait");
  assert.deepEqual(held.engine.agentCalls, []);

  const cleared = await runScenario({
    config: yoloConfig,
    waits: [[/^hold-check-1\/wait$/, () => true]],
    setup: (_w, e) => { e.store.set(HOLD, { since: "t", reason: "live test failed", pr: null, revertPr: null, runId: null }); },
  });
  assert.equal(cleared.outcome.status, "waiting", "the hold is still set after the first wake");
  const released = await runScenario({
    config: yoloConfig,
    waits: [[/^hold-check-1\/wait$/, () => true]],
    setup: (_w, e) => { e.store.set(HOLD, { since: "t", reason: "r", pr: null, revertPr: null, runId: null }); },
    agents: [[/^discuss$/, () => failedAgent("not reached")]],
  });
  assert.equal(released.outcome.waitingOn, "hold-check-2/wait");
});

test("hold: a hold removed while the run waits lets it start", async () => {
  let engineStore: Map<string, unknown> | null = null;
  const r = await runScenario({
    config: yoloConfig,
    waits: [[/^hold-check-1\/wait$/, () => { engineStore?.delete(HOLD); return true; }]],
    setup: (_w, e) => { engineStore = e.store; e.store.set(HOLD, { since: "t", reason: "r", pr: null, revertPr: null, runId: null }); },
  });
  assert.equal(r.outcome.status, "completed");
  assert.ok(r.steps.indexOf("hold-check-2:step") < r.steps.indexOf("discuss:agent"));
});

test("pause: no agent starts until the pause has ended", async () => {
  let startedAt = 0;
  let pausedUntil = 0;
  const r = await runScenario({
    config: yoloConfig,
    waits: [[/pause-wait/, () => false]],
    agents: [[/^discuss$/, () => { startedAt = pausedUntil; return done(spec()); }]],
    setup: (w, e) => {
      pausedUntil = w.clock.now() + 25 * 60000;
      e.store.set("cf/pause", { until: new Date(pausedUntil).toISOString(), reason: "t3 upgrade" });
      w.github.standings = [{ state: "MERGED", checks: "none" }];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal(startedAt, pausedUntil);
  assert.deepEqual(names(r).filter((n) => n.startsWith("discuss/pause")), [
    "discuss/pause-check-1", "discuss/pause-wait-1", "discuss/pause-check-2", "discuss/pause-wait-2",
    "discuss/pause-check-3", "discuss/pause-wait-3", "discuss/pause-check-4",
  ]);
  assert.ok(r.engine.logs.includes("discuss: pause wait timed out, re-checking"));
});

test("pause: `cf unpause` wakes a waiting run at once", async () => {
  let engineStore: Map<string, unknown> | null = null;
  const r = await runScenario({
    config: yoloConfig,
    waits: [[/^discuss\/pause-wait-1$/, () => { engineStore?.delete("cf/pause"); return true; }]],
    setup: (w, e) => {
      engineStore = e.store;
      e.store.set("cf/pause", { until: new Date(w.clock.now() + 600 * 60000).toISOString(), reason: "t3 upgrade" });
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(names(r).filter((n) => n.startsWith("discuss/pause")), ["discuss/pause-check-1", "discuss/pause-wait-1", "discuss/pause-check-2"]);
  assert.ok(r.engine.logs.includes("discuss: pause wait woken by a signal, re-checking"));
});

test("agent usage limit: the whole factory pauses for an hour and the agent is retried on its own thread", async () => {
  const r = await runScenario({
    config: yoloConfig,
    waits: [[/pause-wait/, () => false]],
    agents: [[/^discuss$/, () => failedAgent("429 rate limit")], [/^discuss#2$/, () => done(spec())]],
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.engine.asked, []);
  assert.ok(r.steps.indexOf("discuss/limit:step") < r.steps.indexOf("discuss#2:agent"));
  assert.equal(r.world.merged().length, 1);
});

test("agent failure asks a person: retry runs it again, stop (or no answer) stops the run", async () => {
  const retry = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, (call) => (call === 0 ? failedAgent("crashed") : done({ worktreePath: "/w", branch: "b", commit: "c", summary: "s" }))]],
    asks: [[/implement\/failed$/, () => answer("retry")]],
  });
  assert.equal(retry.outcome.status, "completed");
  assert.equal(retry.engine.asked[0].title, "T-0900 The task: agent step implement failed");
  const stop = await runScenario({
    config: yoloConfig, agents: [[/^implement$/, () => failedAgent("crashed")]], asks: [[/failed$/, () => answer("stop")]],
  });
  assert.equal(stop.outcome.reason, "agent implement failed: crashed");
  const unanswered = await runScenario({
    config: yoloConfig, agents: [[/^implement$/, () => failedAgent("crashed")]], asks: [[/failed$/, () => null]],
  });
  assert.equal(unanswered.outcome.status, "stopped");
});

test("spec gate: an unclear spec is put to a person; their answer revises it and reaches the implementer", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [
      [/^discuss$/, () => done(spec({ ambiguity: 0.9, questions: ["which db?"] }))],
      [/^spec-revise-1$/, () => done(spec({ ambiguity: 0.1 }))],
    ],
    asks: [[/^spec-gate-1$/, () => answer("revise", "use postgres")]],
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "spec-revise-1"), /use postgres/);
  assert.match(briefOf(r, "implement"), /Human answers:\n- use postgres/);
  assert.equal(r.engine.asked.length, 1);
});

test("spec gate: approve goes on, close stops, no answer in seven days stops, five revisions stop", async () => {
  const unclear = [/^discuss$/, () => done(spec({ ambiguity: 0.9 }))] as const;
  const approved = await runScenario({ config: yoloConfig, agents: [unclear], asks: [[/^spec-gate-1$/, () => answer("approve")]] });
  assert.equal(approved.outcome.status, "completed");
  const closed = await runScenario({ config: yoloConfig, agents: [unclear], asks: [[/^spec-gate-1$/, () => answer("close", "no")]] });
  assert.equal(closed.outcome.reason, "closed at the spec gate: no");
  const silent = await runScenario({ config: yoloConfig, agents: [unclear], asks: [[/^spec-gate-1$/, () => null]] });
  assert.equal(silent.outcome.reason, "spec gate: no answer in 7 days");
  const endless = await runScenario({
    config: yoloConfig,
    agents: [unclear, [/^spec-revise-/, () => done(spec({ ambiguity: 0.9, questions: ["still?"] }))]],
    asks: [[/^spec-gate-/, () => answer("revise", "more")]],
  });
  assert.equal(endless.outcome.reason, "spec gate: no approval after 5 rounds");
});

test("a human spec gate (YOLO off) asks even when the spec is clear", async () => {
  const r = await runScenario({ config: { ...baseConfig, specGate: "human" } });
  assert.equal(r.outcome.waitingOn, "spec-gate-1");
});

test("plan gate: with a plan gate the plan is asked, shown and revised like the spec", async () => {
  const r = await runScenario({
    config: { ...baseConfig, planGate: "human" },
    agents: [[/^plan$/, () => done(plan({ risks: ["db lock"] }))]],
    asks: [[/^plan-gate-1$/, () => answer("revise", "avoid the lock")], [/^human-/, () => answer("merge")]],
  });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "plan-revise-1"), /avoid the lock/);
  assert.match(briefOf(r, "implement"), /- avoid the lock/);
  const shown = r.engine.asked.find((a) => a.name === "plan-gate-1");
  assert.equal(shown?.title, "T-0900 The task: approve the plan?");
});

test("plan gate none skips the plan agent", async () => {
  const r = await runScenario({ config: yoloConfig });
  assert.equal(agentNames(r).includes("plan"), false);
});

test("slots: a run waits for a free slot while the repo is full of live runs", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxRunning: 1 },
    setup: (_w, e) => {
      e.otherRuns.push({ id: "run:other", status: "running", tags: ["cf", "app"] });
      e.store.set("cf/slots/app/running", ["run:other"]);
    },
  });
  assert.equal(r.outcome.waitingOn, "slot-start-1/wait");
  assert.deepEqual(r.engine.agentCalls, []);
  assert.deepEqual(r.engine.store.get("cf/slots/app/running"), ["run:other"]);
});

test("slots: a slot held by a run that has ended is taken over", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxRunning: 1 },
    setup: (_w, e) => { e.store.set("cf/slots/app/running", ["run:gone"]); },
  });
  assert.equal(r.outcome.status, "completed");
});

test("slots: the review queue is capped, and only a start slot checks it", async () => {
  const setup = (_w: FakeWorld, e: FakeEngine) => {
    e.otherRuns.push({ id: "run:rev", status: "waiting", tags: [] });
    e.store.set("cf/slots/app/reviewing", ["run:rev"]);
  };
  const capped = await runScenario({ config: { ...yoloConfig, wipReviewCap: 1 }, setup });
  assert.equal(capped.outcome.waitingOn, "slot-start-1/wait");
  const humanFix = await runScenario({
    config: { ...baseConfig, wipReviewCap: 1 }, setup, waits: [[/^slot-start-1\/wait$/, () => { return true; }]],
  });
  assert.equal(humanFix.outcome.status, "waiting");
});

test("a task without an id gets the next one from the store, in its tags, title and PR", async () => {
  const r = await runScenario({ config: yoloConfig, task: { id: undefined } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.engine.runTags, ["cf", "app", "T-0102"]);
  assert.equal(r.engine.runTitle, "T-0102 The task");
  assert.match(r.world.prs[0].title, /^T-0102: /);
  assert.equal(r.engine.store.get("cf/next-id"), 103);
  const second = await runScenario({ config: yoloConfig, task: { id: undefined }, setup: (_w, e) => { e.store.set("cf/next-id", 150); } });
  assert.equal(second.engine.runTitle, "T-0150 The task");
});

test("a task fed from debt is tagged debt", async () => {
  const r = await runScenario({ config: yoloConfig, task: { source: "debt:docs/x.md" } });
  assert.deepEqual(r.engine.runTags, ["cf", "app", "T-0900", "debt"]);
});

test("the implementer and the reviewer must be different models: the run stops before any agent", async () => {
  const r = await runScenario({ config: { ...yoloConfig, reviewer: yoloConfig.implementer } });
  assert.equal(r.outcome.reason, "reviewer must use a different model than the implementer");
  assert.deepEqual(r.engine.agentCalls, []);
});

test("spend limit per task: the run stops before the next agent once the task is over its limit", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, budgetUsd: { perTask: 5, perDay: null } }, setup: (w) => { w.spent = { taskUsd: 7, dayUsd: 0 }; },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /\$7\.00/);
  assert.deepEqual(r.engine.agentCalls, []);
});

test("spend limit per day: the factory pauses until local midnight and the agent waits", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, budgetUsd: { perTask: null, perDay: 5 } },
    setup: (w) => { w.spent = { taskUsd: 1, dayUsd: 6 }; },
  });
  assert.equal(r.outcome.waitingOn, "discuss/pause-wait-1");
  const pause = r.engine.store.get("cf/pause") as { until: string; reason: string };
  assert.ok(Date.parse(pause.until) > Date.parse("2026-11-27T10:00:00Z"));
  assert.match(pause.reason, /\$6\.00/);
  assert.deepEqual(r.engine.agentCalls, []);
});

test("spend limits on but not reached: the run goes on and a later pause stays", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, budgetUsd: { perTask: 5, perDay: 50 } }, setup: (w) => { w.spent = { taskUsd: 1, dayUsd: 2 }; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.ok(names(r).includes("discuss/budget?"));
  assert.equal(r.engine.store.has("cf/pause"), false);
  const later = await runScenario({
    config: { ...yoloConfig, budgetUsd: { perTask: null, perDay: 5 } },
    waits: [[/pause-wait/, () => true]],
    setup: (w, e) => {
      w.spent = { taskUsd: 0, dayUsd: 9 };
      e.store.set("cf/pause", { until: "2099-01-01T00:00:00.000Z", reason: "manual" });
    },
  });
  assert.equal((later.engine.store.get("cf/pause") as { reason: string }).reason, "manual");
});

test("without a limit no budget step is journaled", async () => {
  const r = await runScenario({ config: yoloConfig });
  assert.equal(names(r).some((n) => n.endsWith("/budget?")), false);
});

test("an ended run releases its slots and signals the waiting ones; a stopped run keeps the implementer branch", async () => {
  const stopped = await runScenario({ config: { ...yoloConfig, maxReviewRounds: 1 }, agents: [[/^review-/, () => done(changes("x"))]] });
  assert.deepEqual(stopped.engine.store.get("cf/slots/app/running"), []);
  assert.deepEqual(stopped.engine.store.get("cf/slots/app/reviewing"), []);
  assert.ok(stopped.engine.signals.includes("cf-slot"));
  assert.deepEqual(stopped.world.cleaned.map((c) => c.branchPrefix), [`${IMPLEMENTER_BRANCH}--`]);
  const fromTag = await runScenario({ config: { ...yoloConfig, maxReviewRounds: 1 }, task: { id: undefined }, agents: [[/^review-/, () => done(changes("x"))]] });
  assert.deepEqual(fromTag.world.cleaned.map((c) => c.branchPrefix), ["refs/heads/cf/T-0102-the-task--"]);
});

// ---------- replay after a restart: a completed step never runs twice ----------

test("replay after a restart mid-merge: the merge that already happened is not repeated", async () => {
  const r = await runScenario({ config: yoloConfig, crash: { at: "yolo-merge-1", when: "after-effect" } });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.world.github.mergeAttempts.length, 1);
  assert.equal(r.world.merged().length, 1);
});

test("replay after a restart mid-publish: one PR, the push and the PR are not repeated into a second one", async () => {
  const r = await runScenario({ config: yoloConfig, crash: { at: "publish-pr", when: "after-effect" } });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.world.prs.length, 1);
  assert.equal(r.world.merged().length, 1);
});

test("replay after a restart mid-ready: the PR is readied once", async () => {
  const r = await runScenario({ config: yoloConfig, crash: { at: "yolo-ready", when: "after-effect" } });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.world.merged().length, 1);
  assert.equal(r.world.prs.length, 1);
});

test("replay after a restart between steps: finished agents and steps are not run again", async () => {
  const r = await runScenario({ config: yoloConfig, crash: { at: "implement", when: "after-journal" } });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.outcome.status, "completed");
  assert.equal(agentNames(r).filter((n) => n === "implement").length, 1);
  assert.equal(agentNames(r).filter((n) => n === "discuss").length, 1);
  assert.equal(r.world.verifyRuns.length, 1);
  assert.equal(r.world.pushes.length, 1);
});

test("replay after a restart mid-hold: the hold is set once, with one revert PR", async () => {
  const r = await runScenario({
    config: withLive,
    setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "boom" }]; },
    crash: { at: "yolo-hold", when: "after-effect" },
  });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.world.reverts().length, 1);
  assert.equal(r.world.liveRuns.length, 1);
  assert.ok(r.engine.store.has(HOLD));
});

test("replay of a human-gate run: the merge answered before the restart is applied once", async () => {
  const r = await runScenario({
    config: baseConfig, asks: [[/^human-1$/, () => answer("merge")]], crash: { at: "merge-1", when: "after-effect" },
  });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.world.github.mergeAttempts.length, 1);
  assert.equal(r.world.merged().length, 1);
});

test("every step name is unique within a run, also across fix rounds of every kind", async () => {
  const r = await runScenario({
    config: { ...withLive, e2eCommand: "make e2e" },
    agents: [[/^review-1-1$/, () => done(changes("x"))], [/^accept-1-2$/, () => done(failed)]],
    setup: (w) => {
      w.verifies = [{ ok: false, reason: "verify exit 1", head: "h", tail: "" }];
      w.github.standings = [{ state: "OPEN", checks: "failing" }, { state: "OPEN", checks: "passing" }];
      w.github.refusals = ["merge conflicts"];
      w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal(new Set(r.steps).size, r.steps.length);
});

// ---------- what the pipeline tells the agents, with the real prompt files ----------

test("every placeholder of every prompt is filled by what the pipeline passes", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, planGate: "auto" },
    agents: [[/^review-1-1$/, () => done(changes("x"))], [/^accept-1-2$/, () => done(failed)]],
  });
  assert.equal(r.outcome.status, "completed");
  const wanted = ["discuss", "plan", "implement", "review-1-1", "fix-review-1-1", "accept-1-2", "fix-accept-1-2"];
  for (const name of wanted) assert.ok(agentNames(r).includes(name), `${name} ran`);
  for (const call of r.engine.agentCalls) assert.doesNotMatch(call.brief, /\{\{\w+\}\}/, `${call.name} has an unfilled placeholder`);
});

test("the acceptance checker is told to compare with origin/<base> after a fetch, never the local main", async () => {
  const r = await runScenario({ config: { ...yoloConfig, baseRef: "develop" } });
  const brief = briefOf(r, "accept-1-1");
  assert.match(brief, /git fetch origin develop/);
  assert.match(brief, /origin\/develop/);
  assert.match(brief, /never the local `main`/);
});

test("the spec agent is asked for end-state criteria with a good and a bad example", async () => {
  const r = await runScenario({ config: yoloConfig });
  const brief = briefOf(r, "discuss");
  assert.match(brief, /end state/);
  assert.match(brief, /Good:/);
  assert.match(brief, /Bad:/);
});

test("the rules prompt reaches discuss, plan and implement", async () => {
  const prompts = { ...loadPrompts(), rules: "RULES-MARKER" };
  const r = await runScenario({ config: { ...yoloConfig, planGate: "auto" }, prompts });
  for (const name of ["discuss", "plan", "implement"]) assert.match(briefOf(r, name), /RULES-MARKER/, name);
});

test("the example repo config ships with YOLO, the post-merge command and both spend limits off", () => {
  const configs = createHost({ log: () => {} }).repoConfigs(EXAMPLE_REPOS_DIR);
  const example = configs.ok ? configs.value.find((c) => c.repo === "example")?.raw : undefined;
  assert.ok(example);
  assert.equal(yoloSettings(example).isYolo, false);
  assert.equal(yoloSettings(example).postMerge.command, null);
  assert.equal(isBudgetOn(budgetSettings(example)), false);
});

test("an approved review and a passing acceptance are what the PR body reports", async () => {
  const r = await runScenario({ config: yoloConfig, agents: [[/^review-/, () => done(approve)]] });
  const body = r.world.prs[0].body;
  assert.match(body, /Task T-0900 \(`cf@8`\)/);
  assert.match(body, /review approve \(claude-opus-5-5, 1 round\)/);
  assert.match(body, /acceptance 1\/1/);
  assert.match(body, /verify ✅ `make verify` at 0000000/);
  assert.doesNotMatch(body, /## Spec/);
  const noAcceptance = await runScenario({ config: { ...yoloConfig, acceptance: false, e2eCommand: "make e2e" } });
  assert.doesNotMatch(noAcceptance.world.prs[0].body, /acceptance/);
  assert.match(noAcceptance.world.prs[0].body, /e2e ✅ `make e2e`/);
});
