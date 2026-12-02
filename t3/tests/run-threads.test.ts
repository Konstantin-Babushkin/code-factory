// What the end hook does to the agent threads of a run (lib/run-threads.ts): the journal read, the state read, the decision and the
// interrupt, over the fake t3 CLI and the fake ender. Nothing in it throws: every failure is a line.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import type { T3Run, T3Step } from "../workflows/lib/ports/t3cli.ts";
import { endRunThreads } from "../workflows/lib/run-threads.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";
import { FakeThreadEnder, threadInfo } from "./fakes/threads.ts";

const RUN = "run-1";
const run: T3Run = { runId: RUN, workflow: "cf", version: 8, title: "", status: "stopped", detail: null, startedAt: "2026-11-27T10:00:00.000Z", endedAt: null };
const agentStep = (name: string, threadId: string | null): T3Step => ({ name, kind: "agent", status: "failed", attempts: 1, threadId });

const open = (steps: ReadonlyArray<T3Step>, threads: Record<string, string>) => {
  const cli = new FakeT3Cli();
  cli.holding([{ run, steps }]);
  for (const [id, status] of Object.entries(threads)) cli.holdingThread(id, threadInfo(status));
  const ender = new FakeThreadEnder((id) => cli.holdingThread(id, threadInfo("completed")));
  return { cli, ender, deps: { policy, t3cli: cli, ender } };
};

test("a waiting and a running thread of the run are ended, an idle one is left alone", async () => {
  const { deps, ender } = open([agentStep("implement", "t-wait"), agentStep("review", "t-run"), agentStep("discuss", "t-idle")], { "t-wait": "waiting", "t-run": "running", "t-idle": "completed" });
  const report = await endRunThreads(deps, RUN);
  assert.deepEqual(ender.ended.map((e) => e.threadId), ["t-wait", "t-run"]);
  assert.equal(ender.ended[0]!.reason, `run ${RUN} ended`);
  assert.deepEqual(report.lines, [
    `thread t-wait of run ${RUN} (waiting): ended`,
    `thread t-run of run ${RUN} (running): ended`,
    `thread t-idle of run ${RUN} left alone: completed`,
  ]);
});

test("ending twice interrupts a thread once: the second call finds it idle", async () => {
  const { deps, ender } = open([agentStep("implement", "t-wait")], { "t-wait": "waiting" });
  await endRunThreads(deps, RUN);
  const again = await endRunThreads(deps, RUN);
  assert.equal(ender.ended.length, 1);
  assert.deepEqual(again.lines, [`thread t-wait of run ${RUN} left alone: completed`]);
});

test("a run with no agent thread ends nothing", async () => {
  const { deps, ender } = open([{ name: "slot", kind: "step", status: "completed", attempts: 1, threadId: null }, agentStep("discuss", null)], {});
  assert.deepEqual((await endRunThreads(deps, RUN)).lines, []);
  assert.equal(ender.ended.length, 0);
});

test("a journal that cannot be read is a line, not a failure, and nothing is interrupted", async () => {
  const { deps, cli, ender } = open([agentStep("implement", "t-wait")], { "t-wait": "waiting" });
  cli.exiting("boom");
  const report = await endRunThreads(deps, RUN);
  assert.equal(ender.ended.length, 0);
  assert.deepEqual(report.lines, [`threads of run ${RUN} not ended: the journal could not be read: exit 1: boom`]);
});

test("a thread T3 no longer knows is left alone quietly; a state that cannot be read is named", async () => {
  const gone = open([agentStep("implement", "t-gone")], {});
  assert.deepEqual((await endRunThreads(gone.deps, RUN)).lines, [`thread t-gone of run ${RUN} left alone: unknown`]);
  const unreadable = open([agentStep("implement", "t-x")], { "t-x": "waiting" });
  const realShow = unreadable.cli.showThread.bind(unreadable.cli);
  unreadable.cli.showThread = async (id, n) => (id === "t-x" ? { ok: false, reason: "timed out", isMissing: false } : realShow(id, n));
  const report = await endRunThreads(unreadable.deps, RUN);
  assert.equal(unreadable.ender.ended.length, 0);
  assert.deepEqual(report.lines, [
    `thread t-x of run ${RUN} not ended: its state could not be read: timed out`,
    `thread t-x of run ${RUN} left alone: unknown`,
  ]);
});

test("a failed interrupt is a line and the other threads are still ended", async () => {
  const { deps, ender } = open([agentStep("implement", "t1"), agentStep("review", "t2")], { t1: "waiting", t2: "waiting" });
  ender.answers = [{ kind: "failed", reason: "T3 refused the MCP token" }];
  const report = await endRunThreads(deps, RUN);
  assert.deepEqual(ender.ended.map((e) => e.threadId), ["t1", "t2"]);
  assert.deepEqual(report.lines, [
    `thread t1 of run ${RUN} (waiting): end failed: T3 refused the MCP token`,
    `thread t2 of run ${RUN} (waiting): ended`,
  ]);
});

test("a collaborator that throws is a line too", async () => {
  const { deps, cli } = open([agentStep("implement", "t1")], { t1: "waiting" });
  cli.showRun = async () => {
    throw new Error("kaput");
  };
  assert.deepEqual((await endRunThreads(deps, RUN)).lines, [`threads of run ${RUN} not ended: kaput`]);
  cli.showRun = async () => {
    throw "text";
  };
  assert.deepEqual((await endRunThreads(deps, RUN)).lines, [`threads of run ${RUN} not ended: text`]);
});
