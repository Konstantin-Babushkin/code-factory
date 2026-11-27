// What the pipeline asks of the engine and of the people behind it, as T3 would see it: which agent is started
// with which model, workspace, thread and time limit, which questions a person is shown with which choices, which
// channels the run waits on and for how long, and where the limits of every loop lie. These are the contract
// with T3 and with `cf` (a signal on the wrong channel never wakes anyone), so they are asserted exactly.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Thread } from "../workflows/lib/ports/engine.ts";
import {
  answer, baseConfig, changes, done, failedAgent, plan, runScenario, spec, yoloConfig, type ScenarioResult,
} from "./fakes/scenario.ts";

const callOf = (r: ScenarioResult, name: string) => {
  const c = r.engine.agentCalls.find((x) => x.name === name);
  assert.ok(c, `agent ${name} ran`);
  return c.options;
};
const askOf = (r: ScenarioResult, name: string) => {
  const a = r.engine.asked.find((x) => x.name === name);
  assert.ok(a, `${name} was asked`);
  return a.options;
};
const BRANCH = "cf/T-0900-the-task";

test("agents are started with the model, workspace and time limit of their role", async () => {
  const r = await runScenario({ config: { ...yoloConfig, planGate: "auto" } });
  const implementer = yoloConfig.implementer;
  const reviewer = yoloConfig.reviewer;

  const discuss = callOf(r, "discuss");
  assert.equal(discuss.project, "/repos/app");
  assert.equal(discuss.title, "T-0900 The task");
  assert.deepEqual(discuss.model, implementer);
  assert.equal(discuss.runtimeMode, "full-access");
  assert.deepEqual(discuss.workspace, { type: "worktree", baseRef: "origin/main", branch: BRANCH, startFromOrigin: true });
  assert.equal(discuss.timeout, "1 hour");

  const thread = (name: string) => callOf(r, name).thread;
  assert.ok(thread("plan") !== undefined && thread("plan") === thread("implement"), "plan and implement continue the discuss thread");
  assert.equal(callOf(r, "plan").timeout, "1 hour");
  assert.equal(callOf(r, "implement").timeout, "2 hours");
  assert.equal(callOf(r, "implement").model, undefined, "a continued thread keeps its model");

  const review = callOf(r, "review-1-1");
  assert.equal(review.project, "/repos/app");
  assert.equal(review.title, "T-0900 review 1.1 The task");
  assert.deepEqual(review.model, reviewer);
  assert.equal(review.runtimeMode, "full-access");
  assert.deepEqual(review.workspace, { type: "worktree", baseRef: BRANCH, branch: `${BRANCH}--review-1-1` });
  assert.equal(review.timeout, "1 hour");
  assert.equal(review.thread, undefined, "the reviewer starts its own thread");

  const accept = callOf(r, "accept-1-1");
  assert.equal(accept.title, "T-0900 acceptance 1.1 The task");
  assert.deepEqual(accept.model, reviewer);
  assert.equal(accept.runtimeMode, "full-access");
  assert.deepEqual(accept.workspace, { type: "worktree", baseRef: BRANCH, branch: `${BRANCH}--accept-1-1` });
  assert.equal(accept.timeout, "1 hour");
});

test("fix agents continue the implementer's thread with their own time limit", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^review-1-1$/, () => done(changes("x"))]],
    setup: (w) => { w.github.standings = [{ state: "OPEN", checks: "failing" }, { state: "OPEN", checks: "passing" }]; },
  });
  const implementThread = callOf(r, "implement").thread;
  assert.ok(implementThread);
  assert.equal(callOf(r, "fix-review-1-1").thread, implementThread);
  assert.equal(callOf(r, "fix-review-1-1").timeout, "1 hour");
  assert.equal(callOf(r, "fix-checks-1").thread, implementThread);
  assert.equal(callOf(r, "fix-checks-1").timeout, "2 hours");
  assert.deepEqual(r.steps.filter((s) => /^(yolo|rebase-1000|rebase-2)/.test(s)), [
    "yolo-ready:step", "yolo-settle-0:sleep", "yolo-checks-1:wait", "yolo-checks-read-1:step", "rebase-10001-1-1:step",
    "yolo-push-1:step", "yolo-settle-1:sleep", "yolo-checks-2:wait", "yolo-merge-2:step",
  ]);
});

test("a person is asked at the human gate with the PR, the review and the three choices", async () => {
  const r = await runScenario({ config: baseConfig });
  const ask = askOf(r, "human-1");
  assert.equal(ask.kind, "review");
  assert.equal(ask.timeout, "2 hours");
  assert.deepEqual(ask.links, [{ label: "Pull request", url: r.world.prs[0].url }]);
  assert.deepEqual(ask.choices.map((c) => [c.value, c.requireReason === true]), [["merge", false], ["changes", true], ["close", false]]);
  const data = ask.data as { summary: string; commit: string; review: unknown; acceptance: unknown; mergeRefused?: string };
  assert.equal(data.summary, "did implement");
  assert.equal(data.commit, "0".repeat(39) + "1");
  assert.deepEqual(data.review, { verdict: "approve", goalMet: true, issues: [] });
  assert.equal((data.acceptance as { passed: boolean }).passed, true);
  assert.equal("mergeRefused" in data, false);
  const yolo = await runScenario({ config: yoloConfig, setup: (w) => { w.github.standings = [null]; } });
  assert.equal(yolo.engine.asked[0].title, "T-0900 The task: review the PR");
});

test("a merge GitHub refused for another reason is shown to the person at the gate", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => { w.github.refusals = ["Required status check is expected"]; w.github.mergeStates = [{ mergeability: "mergeable", mergeStatus: "blocked" }]; },
  });
  assert.equal((askOf(r, "human-1").data as { mergeRefused: string }).mergeRefused, "Required status check is expected");
});

test("the spec gate asks with the spec, its text and the three choices; a human answer goes to the revising agent", async () => {
  const unclear = spec({ ambiguity: 0.9, questions: ["which db?"] });
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^discuss$/, () => done(unclear)], [/^spec-revise-1$/, () => done(spec())]],
    asks: [[/^spec-gate-1$/, () => answer("revise", "use postgres")]],
  });
  const ask = askOf(r, "spec-gate-1");
  assert.equal(ask.title, "T-0900 The task: approve the spec?");
  assert.equal(ask.kind, "spec");
  assert.equal(ask.timeout, "7 days");
  assert.deepEqual(ask.choices.map((c) => [c.value, c.requireReason === true]), [["approve", false], ["revise", true], ["close", false]]);
  const data = ask.data as { spec: unknown; text: string };
  assert.deepEqual(data.spec, unclear);
  assert.equal(data.text, ["Goal: Add the thing", "Acceptance:", "- the thing works", "E2E: waived: none", "Questions:", "- which db?", "Ambiguity: 0.9"].join("\n"));
  const revise = callOf(r, "spec-revise-1");
  assert.equal(revise.timeout, "1 hour");
  assert.equal(revise.thread, callOf(r, "implement").thread);
  assert.equal(revise.brief, "A human answered at the spec gate:\n\nuse postgres\n\nRevise the spec and submit it again.");
  assert.match(callOf(r, "implement").brief, /Human answers:\n- use postgres\n/);
});

test("the plan gate shows the plan's steps, files and risks", async () => {
  const r = await runScenario({
    config: { ...baseConfig, planGate: "human" },
    agents: [[/^plan$/, () => done(plan({ steps: ["s1"], files: ["f1"], risks: ["r1"] }))]],
  });
  const data = askOf(r, "plan-gate-1").data as { plan: unknown; text: string };
  assert.equal(data.text, "Steps:\n- s1\nFiles:\n- f1\nRisks:\n- r1");
  assert.deepEqual(data.plan, plan({ steps: ["s1"], files: ["f1"], risks: ["r1"] }));
});

test("answers given at the spec gate reach the plan agent", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, planGate: "auto" },
    agents: [[/^discuss$/, () => done(spec({ ambiguity: 0.9 }))], [/^spec-revise-1$/, () => done(spec())]],
    asks: [[/^spec-gate-1$/, () => answer("revise", "use postgres")]],
  });
  assert.match(callOf(r, "plan").brief, /Human answers so far:\n- use postgres\n/);
});

test("a failed agent step asks whether to retry; the retry continues the failed thread with the same brief and limit", async () => {
  const thread = { name: "failed-thread" } as unknown as Thread;
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => failedAgent("crashed", thread)], [/^implement#2$/, () => done({ worktreePath: "/w", branch: "b", commit: "c", summary: "s" })]],
    asks: [[/implement\/failed$/, () => answer("retry")]],
  });
  const ask = askOf(r, "implement/failed");
  assert.equal(ask.kind, "failure");
  assert.equal(ask.timeout, "3 days");
  assert.deepEqual(ask.data, { reason: "crashed" });
  assert.deepEqual(ask.choices.map((c) => c.value), ["retry", "stop"]);
  const retry = callOf(r, "implement#2");
  assert.equal(retry.thread, thread);
  assert.equal(retry.brief, callOf(r, "implement").brief);
  assert.equal(retry.timeout, "2 hours");
  assert.equal(retry.model, undefined);
  assert.equal(retry.workspace, undefined);
});

test("a failed agent without a thread is retried as it was", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^discuss$/, (call) => (call === 0 ? failedAgent("crashed") : done(spec()))]],
    asks: [[/discuss\/failed$/, () => answer("retry")]],
  });
  assert.deepEqual(callOf(r, "discuss#2").workspace, callOf(r, "discuss").workspace);
  assert.deepEqual(callOf(r, "discuss#2").model, yoloConfig.implementer);
});

test("a usage limit pauses the factory for exactly an hour, with the agent's reason cut to 300 characters", async () => {
  const reason = `429 rate limit ${"x".repeat(400)}`;
  const r = await runScenario({
    config: yoloConfig,
    waits: [[/pause-wait/, () => false]],
    agents: [[/^discuss$/, () => failedAgent(reason)], [/^discuss#2$/, () => done(spec())]],
    setup: (w, e) => {
      const original = e.store.set.bind(e.store);
      e.store.set = (key, value) => {
        if (key === "cf/pause") {
          const p = value as { until: string; reason: string };
          assert.equal(p.until, new Date(Date.parse("2026-11-27T10:00:00.000Z") + 60 * 60000).toISOString());
          assert.equal(p.reason.length, 300);
          assert.ok(p.reason.startsWith("T-0900 The task: 429 rate limit"));
        }
        return original(key, value);
      };
      void w;
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.ok(r.engine.store.has("cf/pause"));
});

test("the run waits on the channels `cf` signals, for the time the policy says", async () => {
  const held = await runScenario({
    config: yoloConfig,
    setup: (_w, e) => { e.store.set("cf/hold/app", { since: "t", reason: "r", pr: null, revertPr: null, runId: null }); },
  });
  assert.deepEqual(held.engine.waitCalls, [{ name: "hold-check-1/wait", channel: "cf-hold", timeout: "10 minutes" }]);

  const slot = await runScenario({
    config: { ...yoloConfig, maxRunning: 1 },
    setup: (_w, e) => {
      e.otherRuns.push({ id: "run:other", status: "waiting", tags: [] });
      e.store.set("cf/slots/app/running", ["run:other"]);
    },
  });
  assert.deepEqual(slot.engine.waitCalls, [{ name: "slot-start-1/wait", channel: "cf-slot", timeout: "10 minutes" }]);

  const paused = await runScenario({
    config: yoloConfig,
    setup: (w, e) => { e.store.set("cf/pause", { until: new Date(w.clock.now() + 95 * 60000).toISOString(), reason: "r" }); },
  });
  assert.deepEqual(paused.engine.waitCalls, [{ name: "discuss/pause-wait-1", channel: "cf-pause", timeout: "10 minutes" }]);
  const shortPause = await runScenario({
    config: yoloConfig,
    setup: (w, e) => { e.store.set("cf/pause", { until: new Date(w.clock.now() + 4 * 60000).toISOString(), reason: "r" }); },
  });
  assert.equal(shortPause.engine.waitCalls[0].timeout, "4 minutes");
});

test("a second attempt at a slot gets its own step name and the slot is taken once there is room", async () => {
  let engineStore: Map<string, unknown> | null = null;
  const r = await runScenario({
    config: { ...yoloConfig, maxRunning: 1 },
    waits: [[/^slot-start-1\/wait$/, () => { engineStore?.set("cf/slots/app/running", []); return true; }]],
    setup: (_w, e) => {
      engineStore = e.store;
      e.otherRuns.push({ id: "run:other", status: "running", tags: [] });
      e.store.set("cf/slots/app/running", ["run:other"]);
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.steps.filter((s) => s.startsWith("slot-start")), ["slot-start-1:step", "slot-start-1/wait:wait", "slot-start-2:step"]);
});

test("slots held by ended runs are dropped, slots of live runs are kept", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxRunning: 2 },
    setup: (_w, e) => {
      e.otherRuns.push({ id: "run:ended", status: "completed", tags: [] }, { id: "run:live", status: "waiting", tags: [] });
      e.store.set("cf/slots/app/running", ["run:ended", "run:live"]);
      e.store.set("cf/slots/app/reviewing", ["run:ended"]);
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.steps.includes("slot-start-1/wait:wait"), false, "an ended run's slot does not block a new run");
});

test("the human gate's fix round takes a slot without the review cap, and gives the slot back after", async () => {
  const r = await runScenario({
    config: { ...baseConfig, wipReviewCap: 1 },
    asks: [[/^human-/, (call) => call === 0 ? answer("changes", "again") : answer("merge")]],
    setup: (_w, e) => {
      // another run enters review while this one waits: the cap is full for a new start, not for a fix round
      const original = e.engine.ask;
      e.engine.ask = (name, options) => {
        if (name === "human-1") {
          e.otherRuns.push({ id: "run:rev", status: "waiting", tags: [] });
          e.store.set("cf/slots/app/reviewing", ["run:rev", "run:test0000000000000001"]);
        }
        return original(name, options);
      };
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.steps.filter((s) => s.startsWith("slot-h1") || s.startsWith("slot-release")), ["slot-release-0:step", "slot-h1-1:step", "slot-release-1:step"]);
});

test("cf@8 reads a refused merge inside the merge step: no yolo-merge-state step; cf@6 and cf@7 keep it", async () => {
  const mergeSteps = async (version: number) =>
    (await runScenario({
      version, config: yoloConfig,
      setup: (w) => {
        w.github.refusals = ["merge conflicts"];
        w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
      },
    })).steps.filter((s) => s.startsWith("yolo-merge"));
  assert.deepEqual(await mergeSteps(8), ["yolo-merge-1:step", "yolo-merge-push-1:step", "yolo-merge-settle-1:sleep", "yolo-merge-2:step"]);
  for (const version of [6, 7]) {
    assert.deepEqual(await mergeSteps(version),
      ["yolo-merge-1:step", "yolo-merge-state-1:step", "yolo-merge-push-1:step", "yolo-merge-settle-1:sleep", "yolo-merge-2:step"], `cf@${version}`);
  }
});

test("the time the YOLO merge waits for checks and settles is fixed", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [],
    setup: (w) => {
      w.github.refusals = ["merge conflicts"];
      w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
    },
  });
  assert.deepEqual(r.engine.sleeps, [
    { name: "yolo-settle-0", duration: "2 minutes" },
    { name: "yolo-merge-settle-1", duration: "2 minutes" },
  ]);
  assert.deepEqual(r.steps.filter((s) => s.startsWith("yolo-merge")), [
    "yolo-merge-1:step", "yolo-merge-state-1:step", "yolo-merge-push-1:step", "yolo-merge-settle-1:sleep", "yolo-merge-2:step",
  ]);
  const checks = await runScenario({
    config: yoloConfig, setup: (w) => { w.github.standings = [{ state: "OPEN", checks: "failing" }, { state: "OPEN", checks: "passing" }]; },
  });
  assert.deepEqual(checks.engine.sleeps.map((s) => s.name), ["yolo-settle-0", "yolo-settle-1"]);
});

// ---------- the limits of every loop ----------

test("verify fixes stop exactly at the configured number", async () => {
  const r = await runScenario({
    config: yoloConfig, setup: (w) => { w.verifies = [() => ({ ok: false, reason: "verify exit 2", head: "abc", tail: "x" })]; },
  });
  assert.deepEqual(r.engine.agentCalls.map((c) => c.name).filter((n) => n.startsWith("fix-check")), ["fix-check-1-1-1", "fix-check-1-1-2"]);
  assert.equal(r.world.verifyRuns.length, 3);
});

test("merge conflict rounds stop exactly at the configured number", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxReviewRounds: 2 },
    setup: (w) => {
      w.github.refusals = ["merge conflicts", "merge conflicts", "merge conflicts", "merge conflicts"];
      w.github.mergeStates = [() => ({ mergeability: "conflicting", mergeStatus: "dirty" })];
    },
  });
  assert.equal(r.outcome.reason, "merge still conflicts after 2 fix rounds: merge conflicts");
  assert.equal(r.world.github.mergeAttempts.length, 3);
});

test("failing checks rounds stop exactly at the configured number", async () => {
  const r = await runScenario({
    config: { ...yoloConfig, maxReviewRounds: 2 }, setup: (w) => { w.github.standings = [() => ({ state: "OPEN", checks: "failing" })]; },
  });
  assert.equal(r.outcome.reason, "checks still failing after 2 fix rounds");
  assert.deepEqual(r.engine.agentCalls.map((c) => c.name).filter((n) => n.startsWith("fix-checks")), ["fix-checks-1", "fix-checks-2"]);
});

test("a gate gives up after five rounds of answers, not four", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^discuss$/, () => done(spec({ ambiguity: 0.9 }))], [/^spec-revise-/, () => done(spec({ ambiguity: 0.9, questions: ["?"] }))]],
    asks: [[/^spec-gate-/, () => answer("revise", "more")]],
  });
  assert.equal(r.outcome.reason, "spec gate: no approval after 5 rounds");
  assert.deepEqual(r.engine.agentCalls.map((c) => c.name).filter((n) => n.startsWith("spec-revise")), [1, 2, 3, 4, 5].map((n) => `spec-revise-${n}`));
});

test("a revised spec is not asked again when it is clear, but a person is asked again when it is not", async () => {
  const r = await runScenario({
    config: { ...baseConfig, specGate: "human" },
    agents: [[/^spec-revise-1$/, () => done(spec({ ambiguity: 0.9 }))]],
    asks: [[/^spec-gate-1$/, () => answer("revise", "x")], [/^spec-gate-2$/, () => answer("approve")], [/^human-/, () => answer("merge")]],
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.engine.asked.map((a) => a.name).filter((n) => n.startsWith("spec-gate")), ["spec-gate-1", "spec-gate-2"]);
  const clear = await runScenario({
    config: { ...baseConfig, specGate: "human" },
    asks: [[/^spec-gate-1$/, () => answer("revise", "x")], [/^human-/, () => answer("merge")]],
  });
  assert.deepEqual(clear.engine.asked.map((a) => a.name).filter((n) => n.startsWith("spec-gate")), ["spec-gate-1"]);
});

test("the human gate polls at most 400 times", async () => {
  const r = await runScenario({ config: baseConfig, asks: [[/^human-/, () => null]] });
  assert.equal(r.outcome.reason, "human gate: too many polls");
  assert.equal(r.steps.filter((s) => s.startsWith("pr-poll-")).length, 400);
});

test("a human change round fixes are counted: the last allowed round still runs", async () => {
  const r = await runScenario({
    config: { ...baseConfig, maxHumanRounds: 2 },
    asks: [[/^human-/, (call) => (call < 2 ? answer("changes", "again") : answer("merge"))]],
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { changes: number }).changes, 2);
});

test("the poll of a GitHub review is made against the time of the last push", async () => {
  const r = await runScenario({ config: baseConfig, asks: [[/^human-/, (call) => (call === 0 ? null : answer("merge"))]] });
  assert.deepEqual(r.world.github.pollsSince, ["2026-11-27T10:00:00.000Z"]);
});

test("acceptance feedback lists only the criteria that were not met", async () => {
  const mixed = { passed: false, results: [{ criterion: "A ok", met: true, evidence: "yes" }, { criterion: "B bad", met: false, evidence: "no" }] };
  const r = await runScenario({ config: yoloConfig, agents: [[/^accept-1-1$/, () => done(mixed)]] });
  const brief = callOf(r, "fix-accept-1-1").brief;
  assert.match(brief, /- B bad — no/);
  assert.doesNotMatch(brief, /A ok/);
});

test("the acceptance brief names the verify command and the commit it passed at, so the checker never re-runs it", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => { w.verifies = [{ ok: true, reason: "verify passed", head: "abc1234def", tail: "" }]; },
  });
  const brief = callOf(r, "accept-1-1").brief;
  assert.match(brief, /ran `make verify` and it passed at commit `abc1234def`/);
  assert.match(brief, /Never re-run `make verify`/);
  assert.doesNotMatch(brief, /\{\{\w+\}\}/);
});

test("after a failed verify and a fix, the acceptance brief carries the commit of the verify that passed", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.verifies = [
        { ok: false, reason: "verify exit 2", head: "failedhead", tail: "x" },
        { ok: true, reason: "verify passed", head: "greenhead", tail: "" },
      ];
    },
  });
  const brief = callOf(r, "accept-1-1").brief;
  assert.match(brief, /passed at commit `greenhead`/);
  assert.doesNotMatch(brief, /failedhead/);
});

test("a revert PR that cannot be made or found is reported for what it is", async () => {
  const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };
  const broken = await runScenario({
    config: withLive,
    setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "a\nb\nc\nd\ne\n" }]; w.github.isRevertAvailable = false; w.github.isRevertByGitBroken = true; },
  });
  assert.match(broken.outcome.reason ?? "", /merged, revert PR not opened \(open one by hand\), app on hold \(cf unhold app\)$/);
  assert.equal((broken.engine.store.get("cf/hold/app") as { revertPr: string | null }).revertPr, null);
  assert.match((broken.engine.store.get("cf/hold/app") as { reason: string }).reason, /\(scripts\/live-check\): c \| d \| e$/);
  const missing = await runScenario({
    config: withLive, setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "boom" }]; w.github.isRevertPrListed = false; },
  });
  assert.match(missing.outcome.reason ?? "", /revert requested via GitHub; PR not found yet, check open PRs, app on hold/);
});

test("the PR is created as a draft by the pipeline with the task id in its title, from the branch of the task", async () => {
  const r = await runScenario({ config: baseConfig });
  assert.equal(r.world.prs[0].title, "T-0900: The task");
  assert.equal(r.world.prs[0].head, BRANCH);
  assert.deepEqual(r.world.pushes[0], { worktree: "/worktrees/task", branch: BRANCH });
  const published = r.engine.journal.find((j) => j.name === "publish-pr");
  assert.deepEqual(published?.value, { url: r.world.prs[0].url, created: true });
});

test("a PR that already exists for the branch is reused after a restart, not created twice", async () => {
  const r = await runScenario({ config: baseConfig, crash: { at: "publish-pr", when: "after-effect" } });
  assert.equal(r.world.prs.length, 1);
  assert.deepEqual(r.engine.journal.find((j) => j.name === "publish-pr")?.value, { url: r.world.prs[0].url, created: false });
});

test("publishing the PR: a GitHub that cannot say whether the branch has a PR, or refuses to create one, fails the run without a second PR", async () => {
  const unsure = await runScenario({ config: baseConfig, setup: (w) => { w.github.lookupFailure = "network down"; } });
  assert.equal(unsure.outcome.status, "failed");
  assert.match(unsure.outcome.reason ?? "", /looking for the PR of cf\/T-0900-the-task failed: .*network down/);
  assert.equal(unsure.world.prs.length, 0);
  const refused = await runScenario({ config: baseConfig, setup: (w) => { w.github.createFailure = "HTTP 422"; } });
  assert.equal(refused.outcome.status, "failed");
  assert.match(refused.outcome.reason ?? "", /creating the PR failed: .*HTTP 422/);
  assert.equal(refused.world.prs.length, 0);
});

test("signals: a released slot wakes the runs waiting for one", async () => {
  const r = await runScenario({ config: baseConfig });
  assert.deepEqual(r.engine.signals, ["cf-slot"]);
});

test("the cleanup of an ended run covers the run's own worktrees", async () => {
  const r = await runScenario({ config: yoloConfig });
  assert.deepEqual(r.world.cleaned, [{ runId: "run:test0000000000000001", branchPrefix: "refs/heads/cf/T-0900-the-task" }]);
});
