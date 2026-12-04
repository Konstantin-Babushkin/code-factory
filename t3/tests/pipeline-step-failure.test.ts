// cf@11 (L84): a step with external I/O that throws is data. An idempotent step retries with backoff first, every step then asks a
// person (retry / stop); the ask frees the run's running slot when it holds one, a retry takes one again, stop and timeout end the run.
// cf@8 to cf@10 keep the plain step (their failure pauses the run at the engine, which the fake shows as a failed run with no ask).
import assert from "node:assert/strict";
import { test } from "node:test";

import type { FakeEngine } from "./fakes/engine.ts";
import { answer, baseConfig, RUN_ID, runScenario, yoloConfig, type AskRule, type ScenarioOptions, type ScenarioResult } from "./fakes/scenario.ts";
import type { Cfg, Check } from "../workflows/lib/pipeline.ts";
import { STEP_RETRY } from "../workflows/lib/policy.ts";

const RUNNING = "cf/slots/app/running";
const REVIEWING = "cf/slots/app/reviewing";
const OTHER_RUN = "run:test0000000000000002";
const solo: Cfg = { ...yoloConfig, maxRunning: 1 };
const withLive: Cfg = { ...solo, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };

const boom = (): never => {
  throw new Error("connection reset");
};
const okCheck: Check = { ok: true, reason: "verify passed", head: "head0", tail: "" };
// The first `times` calls throw, then the default answer.
const failing = <A>(times: number, then: A): ReadonlyArray<A | (() => A)> => [...Array.from({ length: times }, () => boom), then];
const TRIES = 1 + STEP_RETRY.times;
const verifyFails = (times: number): Partial<ScenarioOptions> => ({ setup: (w) => { w.verifies = failing(times, okCheck); } });
const retryAt = (step: string): AskRule => [new RegExp(`^${step}/failed$`), () => answer("retry")];
const steps = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const bodyRuns = (r: ScenarioResult, name: string): number => r.engine.bodyRuns.filter((n) => n === name).length;

test("cf@11: an idempotent step that throws once is retried inside the step: no ask, one journaled step", async () => {
  const r = await runScenario({ version: 11, config: solo, ...verifyFails(1) });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.engine.asked.length, 0);
  assert.equal(bodyRuns(r, "verify-1-1-1"), 2);
  assert.equal(steps(r).filter((s) => s.startsWith("verify-")).length, 1);
});

test("cf@11: an idempotent step that throws on every try asks a person after its retries, and the run waits without its slot", async () => {
  const r = await runScenario({ version: 11, config: solo, ...verifyFails(99) });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "verify-1-1-1/failed");
  assert.equal(bodyRuns(r, "verify-1-1-1"), TRIES, "the first try and the bounded retries");
  assert.deepEqual(r.engine.store.get(RUNNING), [], "the slot is given back");
  assert.equal(r.engine.store.get(REVIEWING), undefined, "the run is not counted as reviewing");
  assert.ok(r.engine.signals.includes("cf-slot"), "a waiting run of the repo is woken");
  assert.ok(steps(r).includes("slot-release-failed-verify-1-1-1"));
  const ask = r.engine.asked[0];
  assert.equal(ask?.options.kind, "failure");
  assert.deepEqual(ask?.options.choices.map((c) => c.value), ["retry", "stop"]);
  assert.deepEqual(ask?.options.data, { reason: "connection reset" });
  assert.match(r.engine.logs.join("\n"), /step verify-1-1-1 failed: connection reset/);
});

test("cf@11: a retry answer takes a slot again, runs the step under a new name and the run goes on", async () => {
  const r = await runScenario({ version: 11, config: solo, ...verifyFails(TRIES), asks: [retryAt("verify-1-1-1")] });
  assert.equal(r.outcome.status, "completed");
  const names = steps(r);
  assert.ok(names.indexOf("slot-release-failed-verify-1-1-1") < names.indexOf("slot-failed-verify-1-1-1-1") && names.indexOf("slot-failed-verify-1-1-1-1") < names.indexOf("verify-1-1-1#2"), names.join(" "));
  assert.match(r.engine.logs.join("\n"), new RegExp(`slot taken again \\(run ${RUN_ID}\\): after the failure ask verify-1-1-1/failed`));
});

test("cf@11: after a retry answer the run waits for a slot when the repo is full, and never exceeds maxRunning", async () => {
  const box: { engine?: FakeEngine } = {};
  const r = await runScenario({
    version: 11, config: solo,
    setup: (w, engine) => {
      box.engine = engine;
      w.verifies = failing(99, okCheck);
    },
    asks: [[/^verify-1-1-1\/failed$/, () => {
      box.engine?.store.set(RUNNING, [OTHER_RUN]);
      box.engine?.otherRuns.push({ id: OTHER_RUN, status: "running", tags: ["cf", "app"] });
      return answer("retry");
    }]],
  });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "slot-failed-verify-1-1-1-1/wait");
  assert.deepEqual(r.engine.store.get(RUNNING), [OTHER_RUN]);
});

test("cf@11: stop ends the run with a reason that names the step and its error, holding no slot", async () => {
  const r = await runScenario({ version: 11, config: solo, ...verifyFails(99), asks: [[/^verify-1-1-1\/failed$/, () => answer("stop")]] });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "step verify-1-1-1 failed: connection reset");
  assert.deepEqual(r.engine.store.get(RUNNING), []);
  assert.ok(!steps(r).some((s) => s.startsWith("slot-failed-")), "no slot taken again");
});

test("cf@11: no answer within the ask timeout ends the run like stop", async () => {
  const r = await runScenario({ version: 11, config: solo, ...verifyFails(99), asks: [[/^verify-1-1-1\/failed$/, () => null]] });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^step verify-1-1-1 failed: connection reset$/);
  assert.equal(r.engine.asked[0]?.options.timeout, "3 days");
  assert.deepEqual(r.engine.store.get(RUNNING), []);
});

test("cf@11: a step that must not run twice (the live test) gets no automatic retry and goes straight to the ask", async () => {
  const r = await runScenario({
    version: 11, config: withLive,
    setup: (w) => { w.lives = [boom, { ok: true, head: "livehead", tail: "live ok" }]; },
    asks: [retryAt("yolo-live")],
  });
  assert.equal(bodyRuns(r, "yolo-live"), 1);
  assert.equal(bodyRuns(r, "yolo-live#2"), 1);
  assert.ok(steps(r).includes("slot-release-failed-yolo-live"));
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged, live test passed");
});

test("cf@11: with holdSlotWhenBlocked the run keeps its slot through the failure ask", async () => {
  const r = await runScenario({ version: 11, config: { ...solo, holdSlotWhenBlocked: true }, ...verifyFails(99) });
  assert.equal(r.outcome.waitingOn, "verify-1-1-1/failed");
  assert.deepEqual(r.engine.store.get(RUNNING), [RUN_ID]);
  assert.ok(!steps(r).some((s) => s.startsWith("slot-release-failed-")));
  const retried = await runScenario({ version: 11, config: { ...solo, holdSlotWhenBlocked: true }, ...verifyFails(TRIES), asks: [retryAt("verify-1-1-1")] });
  assert.equal(retried.outcome.status, "completed");
  assert.ok(!steps(retried).some((s) => s.startsWith("slot-failed-")), "it never gave the slot back, so it takes none");
});

test("cf@11: a step that fails while the run waits at the review gate frees nothing, and its retry takes no slot", async () => {
  const humanGate: Cfg = { ...baseConfig, maxRunning: 1 };
  const r = await runScenario({
    version: 11, config: humanGate,
    setup: (w) => { w.github.polls = [...failing(TRIES, { state: "open", changesRequested: null })]; },
    asks: [[/^human-1$/, () => null], retryAt("pr-poll-1")],
  });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "human-2", "the retried poll saw an open PR, the next review ask waits");
  const names = steps(r);
  assert.ok(names.includes("pr-poll-1#2"));
  assert.ok(!names.some((s) => s.startsWith("slot-release-failed-") || s.startsWith("slot-failed-")), names.join(" "));
  assert.deepEqual(r.engine.store.get(RUNNING), []);
  assert.deepEqual(r.engine.store.get(REVIEWING), [RUN_ID]);
});

test("cf@11: a failure before the start slot (the prompts) holds no slot, so the ask frees none and a retry takes none until the start slot", async () => {
  const r = await runScenario({ version: 11, config: solo, promptLoadFailures: TRIES, asks: [retryAt("prompts")] });
  assert.equal(r.outcome.status, "completed");
  const names = steps(r);
  assert.ok(names.includes("prompts#2"));
  assert.ok(!names.some((s) => s.startsWith("slot-release-failed-") || s.startsWith("slot-failed-")), names.join(" "));
  assert.ok(names.indexOf("prompts#2") < names.indexOf("slot-start-1"), "the start slot comes after the retried step");
});

for (const version of [8, 9, 10]) {
  test(`cf@${version}: a throwing step is still a plain step: no failure ask, no retry (the engine pauses the run)`, async () => {
    const r = await runScenario({ version, config: solo, ...verifyFails(99) });
    assert.equal(r.outcome.status, "failed");
    assert.equal(r.engine.asked.length, 0);
    assert.equal(r.engine.bodyRuns.length, 0);
    assert.ok(!steps(r).some((s) => s.includes("/failed")));
  });
}
