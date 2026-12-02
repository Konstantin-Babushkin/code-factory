// A run that ends in any way leaves no agent thread of its own working (L76, T-0251): the end hook ends the threads the
// run's journal lists. The thread of an agent step that timed out is already interrupted by T3; the one whose agent started a
// background task is `waiting` and, left alone, starts a new turn when the task exits.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Thread } from "../workflows/lib/ports/engine.ts";
import { answer, baseConfig, failedAgent, RUN_ID, runScenario, yoloConfig } from "./fakes/scenario.ts";
import { BLOCK } from "./fakes/engine.ts";

const threadOf = (name: string): Thread => ({ name }) as unknown as Thread;
const timedOut = (name: string) => failedAgent("the agent's turn was stopped: it was not done after 2 hours", threadOf(name));

for (const version of [8, 9]) {
  test(`cf@${version}: a run stopped after an agent step failed ends the thread that step left waiting`, async () => {
    const r = await runScenario({
      version, config: yoloConfig,
      agents: [[/^implement$/, () => timedOut("implement")]],
      asks: [[/implement\/failed$/, () => answer("stop")]],
      threadStatuses: { implement: "waiting" },
    });
    assert.equal(r.outcome.status, "stopped");
    assert.deepEqual(r.threads.ender.ended, [{ threadId: "implement", reason: `run ${RUN_ID} ended` }]);
    assert.ok(r.engine.logs.some((l) => l.includes(`thread implement of run ${RUN_ID} (waiting): ended`)), r.engine.logs.join("\n"));
  });
}

test("a stopped run does not touch the threads that are already idle (a timed-out step's thread is interrupted by T3)", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => timedOut("implement")]],
    asks: [[/implement\/failed$/, () => answer("stop")]],
    threadStatuses: { implement: "interrupted", discuss: "completed" },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(r.threads.ender.ended, []);
});

test("a completed run ends a thread a finished agent left waiting on a background task, and only that one", async () => {
  const r = await runScenario({ config: yoloConfig, threadStatuses: { implement: "waiting", "review-1-1": "running" } });
  assert.equal(r.outcome.status, "completed");
  const ended = r.threads.ender.ended.map((e) => e.threadId);
  assert.ok(ended.includes("implement"), ended.join(","));
  assert.ok(ended.includes("review-1-1"), ended.join(","));
  assert.ok(!ended.includes("discuss"), ended.join(","));
});

test("a cancelled run ends the thread of the agent step it had finished before the cancel", async () => {
  const r = await runScenario({
    config: baseConfig, cancelWhenBlocked: true,
    agents: [[/^accept-/, () => BLOCK]],
    threadStatuses: { implement: "waiting" },
  });
  assert.equal(r.outcome.status, "cancelled");
  assert.deepEqual(r.threads.ender.ended.map((e) => e.threadId), ["implement"]);
});

test("the end hook ends threads before it removes the run's worktree and stack", async () => {
  const order: string[] = [];
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => timedOut("implement")]],
    asks: [[/implement\/failed$/, () => answer("stop")]],
    threadStatuses: { implement: "waiting" },
    setup: (world, _engine, threads) => {
      const cleanup = world.git.cleanup;
      world.git.cleanup = async (args) => { order.push("cleanup"); await cleanup(args); };
      const endThread = threads.ender.endThread.bind(threads.ender);
      threads.ender.endThread = async (id, reason) => { order.push("end-thread"); return endThread(id, reason); };
    },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(order, ["end-thread", "cleanup"]);
});

test("an end hook whose journal read fails still releases the slot and cleans up, and says why", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => timedOut("implement")]],
    asks: [[/implement\/failed$/, () => answer("stop")]],
    threadStatuses: { implement: "waiting" },
    setup: (_world, _engine, threads) => threads.cli.exiting("T3 is down"),
  });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.world.cleaned.length, 1);
  assert.equal(r.threads.ender.ended.length, 0);
  assert.ok(r.engine.logs.some((l) => l.includes(`threads of run ${RUN_ID} not ended: the journal could not be read`)), r.engine.logs.join("\n"));
  assert.ok(r.engine.signals.includes("cf-slot"));
});

test("ending the run's threads a second time interrupts nothing again", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => timedOut("implement")]],
    asks: [[/implement\/failed$/, () => answer("stop")]],
    threadStatuses: { implement: "waiting" },
  });
  assert.equal(r.threads.ender.ended.length, 1);
  await r.threads.end(RUN_ID);
  assert.equal(r.threads.ender.ended.length, 1);
});

test("a failed agent step with no thread has nothing to end", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^discuss$/, () => failedAgent("could not be started")]],
    asks: [[/failed$/, () => answer("stop")]],
  });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(r.threads.ender.ended, []);
});

test("a refused interrupt is logged with run, thread and reason; the slot is released, the worktree cleaned and the run still ends stopped", async () => {
  const r = await runScenario({
    config: yoloConfig,
    agents: [[/^implement$/, () => timedOut("implement")]],
    asks: [[/implement\/failed$/, () => answer("stop")]],
    threadStatuses: { implement: "waiting" },
    setup: (_world, _engine, threads) => {
      threads.ender.answers = [{ kind: "failed", reason: "T3 refused the MCP token" }];
    },
  });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(r.threads.ender.ended.map((e) => e.threadId), ["implement"]);
  assert.ok(r.engine.logs.some((l) => l.includes(`thread implement of run ${RUN_ID} (waiting): end failed: T3 refused the MCP token`)), r.engine.logs.join("\n"));
  assert.equal(r.world.cleaned.length, 1);
  assert.ok(r.engine.signals.includes("cf-slot"));
});
