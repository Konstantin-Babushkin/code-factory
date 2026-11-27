// Scenarios of the red-first step of cf@6 (cf-ports task 3b) on the fake engine: what the pipeline does when the
// branch's tests do or do not fail on the base. Observable results only: the outcome, what the implementer was
// told, which steps ran.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { RedCheck } from "../workflows/lib/pipeline.ts";
import { changes, done, runScenario, spec, yoloConfig, failed, type ScenarioResult } from "./fakes/scenario.ts";

const fixSpec = (): ReturnType<typeof spec> => spec({ kind: "fix" });
const asFix = [[/^discuss$/, () => done(fixSpec())]] as const;
const red: RedCheck = { files: [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "fails" }] };
const green: RedCheck = { files: [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "passes" }] };
const noTests: RedCheck = { files: [] };
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const briefOf = (r: ScenarioResult, agent: string): string => r.engine.agentCalls.find((c) => c.name === agent)?.brief ?? "";
const fixChecks = (r: ScenarioResult): number => r.engine.agentCalls.filter((c) => c.name.startsWith("fix-check-")).length;
const NO_RED_TEST = /no test reproduces the bug/;

test("a fix whose new test fails on the base goes straight to the review", async () => {
  const r = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [red]; } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.engine.agentCalls.filter((c) => c.name.startsWith("fix-")).length, 0);
  const order = names(r);
  assert.ok(order.indexOf("verify-1-1-1") < order.indexOf("red-check-1-1-1"));
  assert.ok(order.indexOf("red-check-1-1-1") < order.indexOf("review-1-1"));
  assert.equal(r.world.prs.length, 1);
});

test("a fix whose new test passes on the base is sent back once, then passes with a real red test", async () => {
  const r = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [green, red]; } });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-check-1-1-1"), NO_RED_TEST);
  assert.match(briefOf(r, "fix-check-1-1-1"), /t3\/tests\/new\.test\.ts \(new\): passes on origin\/main/);
  assert.match(briefOf(r, "fix-check-1-1-1"), /FAILS on origin\/main's code/);
  assert.equal(fixChecks(r), 1);
  assert.deepEqual(names(r).filter((n) => n.startsWith("red-check-")), ["red-check-1-1-1", "red-check-1-1-2"]);
  assert.equal(r.world.verifyRuns.length, 2, "the fix is verified again before the next red check");
});

test("a fix with no changed test file at all is sent back", async () => {
  const r = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [noTests, red]; } });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-check-1-1-1"), /No test file was added or changed on the branch/);
});

test("a fix that never gets a red test stops after the allowed fixes, no PR is made", async () => {
  const r = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [() => green]; } });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "still failing after 2 fixes: no test reproduces the bug");
  assert.equal(r.world.prs.length, 0);
});

test("a fix whose only new test imports fast-check and cannot load it on the base is sent back, not counted red", async () => {
  const missing: RedCheck = { files: [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "missing-dependency" }] };
  const r = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [missing, red]; } });
  assert.equal(r.outcome.status, "completed");
  assert.match(briefOf(r, "fix-check-1-1-1"), NO_RED_TEST);
  assert.match(briefOf(r, "fix-check-1-1-1"), /t3\/tests\/new\.test\.ts \(new\): an npm package it imports is missing on the base/);
  assert.equal(fixChecks(r), 1);
});

test("a change is never sent back, whatever the tests did on the base; the results are logged", async () => {
  for (const found of [green, noTests]) {
    const r = await runScenario({ version: 6, config: yoloConfig, setup: (w) => { w.redChecks = [found]; } });
    assert.equal(r.outcome.status, "completed");
    assert.equal(r.engine.agentCalls.filter((c) => c.name.startsWith("fix-")).length, 0);
    assert.ok(r.engine.logs.some((l) => /red-check-1-1-1: kind change, pass/.test(l)), "the decision is logged");
  }
});

test("a spec that says kind change is a change", async () => {
  const r = await runScenario({
    version: 6, config: yoloConfig, agents: [[/^discuss$/, () => done(spec({ kind: "change" }))]], setup: (w) => { w.redChecks = [green]; },
  });
  assert.equal(r.outcome.status, "completed");
});

test("a new error on the base counts for a fix only when the test file is new", async () => {
  const errors = (isNew: boolean): RedCheck => ({ files: [{ path: "t3/tests/x.test.ts", isNew, outcome: "errors" }] });
  const newFile = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [errors(true)]; } });
  assert.equal(newFile.outcome.status, "completed");
  assert.equal(fixChecks(newFile), 0);
  const changedFile = await runScenario({ version: 6, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [errors(false), red]; } });
  assert.match(briefOf(changedFile, "fix-check-1-1-1"), NO_RED_TEST);
});

test("the repo's test command and the branch's worktree reach the red check", async () => {
  const r = await runScenario({
    version: 6, config: { ...yoloConfig, testCommand: "npx vitest run {{file}}" }, setup: (w) => { w.redChecks = [red]; },
  });
  assert.deepEqual(r.world.redCheckRuns, [{ worktree: "/worktrees/task", testCommand: "npx vitest run {{file}}" }]);
  const without = await runScenario({ version: 6, config: yoloConfig });
  assert.equal(without.world.redCheckRuns[0].testCommand, null);
});

test("cf@5 has no red check: a fix without a red test goes through, no step, no run on the base", async () => {
  const r = await runScenario({ version: 5, config: yoloConfig, agents: asFix, setup: (w) => { w.redChecks = [green]; } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(names(r).some((n) => n.startsWith("red-check-")), false);
  assert.equal(r.world.redCheckRuns.length, 0);
});

test("the red check runs after every verify: a review round and an acceptance round each run their own", async () => {
  const r = await runScenario({
    version: 6, config: yoloConfig,
    agents: [[/^discuss$/, () => done(fixSpec())], [/^review-1-1$/, () => done(changes("x"))], [/^accept-1-2$/, () => done(failed)]],
    setup: (w) => { w.redChecks = [red]; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(names(r).filter((n) => n.startsWith("red-check-")), ["red-check-1-1-1", "red-check-1-2-1", "red-check-1-3-1"]);
  assert.equal(new Set(r.steps).size, r.steps.length, "every step name is unique");
});

test("replay: a restart after the red check was journaled does not run it again", async () => {
  const r = await runScenario({
    version: 6, config: yoloConfig, agents: asFix, crash: { at: "red-check-1-1-1", when: "after-journal" },
  });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.world.redCheckRuns.length, 1);
});

test("replay: a restart in the middle of the red check runs it again and the send-back is not doubled", async () => {
  const r = await runScenario({
    version: 6, config: yoloConfig, agents: asFix, crash: { at: "red-check-1-1-1", when: "after-effect" },
    setup: (w) => { w.redChecks = [green, green, red]; },
  });
  assert.equal(r.outcome.restarts, 1);
  assert.equal(r.outcome.status, "completed");
  assert.equal(fixChecks(r), 1);
});

test("the spec agent is asked for the kind of the task and told that a fix needs a test that fails first", async () => {
  const r = await runScenario({ version: 6, config: yoloConfig });
  assert.match(briefOf(r, "discuss"), /kind: `fix` when the task repairs a bug/);
  assert.match(briefOf(r, "discuss"), /test that fails on the code before your change/);
});
