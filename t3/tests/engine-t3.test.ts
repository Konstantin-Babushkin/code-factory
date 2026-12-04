// What the pipeline gets from the real engine adapter: each Engine and PullRequestEffects call arrives at T3 with the
// arguments the pipeline gave, and T3's answers (Option, step outcomes, runs) come back as the engine port's plain
// values. Over a typed fake of the T3 globals; how the real runtime journals and replays is checked live only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Eff, Sch } from "../workflows/lib/ports/engine.ts";
import { createT3Engine } from "../workflows/lib/ports/engine-t3.ts";
import { createFakeT3, none, NULL_SCHEMA, runEffect, SkippedRun, some, StoppedRun } from "./fakes/t3-globals.ts";

const setup = () => {
  const fake = createFakeT3();
  const t3 = createT3Engine(fake.globals);
  const run = <A>(e: Eff<A>): Promise<A> => runEffect(e as unknown as Effect.Effect<A>);
  return { fake, ...t3, run };
};
const schema = <A>(): Sch<A> => ({} as Sch<A>);

test("step: the body runs as the step's effect, and the step is named with its result schema", async () => {
  const { fake, engine, run } = setup();
  const returns = schema<number>();
  const effect = engine.step("work", returns, function* () {
    yield* engine.title("inside");
    return 42;
  });
  assert.deepEqual(fake.calls, [{ op: "T3.step", args: ["work", { returns }] }], "nothing of the body ran yet");
  assert.equal(await run(effect), 42);
  assert.deepEqual(fake.calls.map((c) => c.op), ["T3.step", "T3.title"]);
});

test("stepTry: a body that returns is done with its value, one that throws is failed with the message", async () => {
  const { fake, engine, run } = setup();
  const returns = schema<string>();
  assert.deepEqual(await run(engine.stepTry("a", returns, function* () { yield* engine.logInfo("running"); return "fine"; })), { outcome: "done", value: "fine" });
  assert.deepEqual(await run(engine.stepTry("b", returns, function* () { yield* engine.logInfo("running"); throw new Error("boom"); })), { outcome: "failed", reason: "boom" });
  const tries = fake.calls.filter((c) => c.op === "T3.step.try");
  assert.deepEqual(tries.map((c) => c.args[0]), ["a", "b"]);
  assert.deepEqual(tries[0]?.args[1], { returns });
});

test("stepTry with retry: T3 gets the retry count and an exponential schedule from the first wait; without Schedule it throws", async () => {
  const { fake, engine, run } = setup();
  const returns = schema<string>();
  assert.deepEqual(
    await run(engine.stepTry("net", returns, function* () { yield* engine.logInfo("running"); return "fine"; }, { retry: { times: 3, seconds: 30 } })),
    { outcome: "done", value: "fine" },
  );
  const tries = fake.calls.filter((c) => c.op === "T3.step.try");
  assert.deepEqual(tries[0]?.args[1], { returns, retry: { times: 3, schedule: { exponential: "30 seconds" } } });
  assert.deepEqual(fake.calls.filter((c) => c.op === "Schedule.exponential").map((c) => c.args), [["30 seconds"]]);
  const bare = createT3Engine({ ...fake.globals, Schedule: undefined });
  assert.throws(() => bare.engine.stepTry("net", returns, function* () { yield* bare.engine.logInfo("x"); return "x"; }, { retry: { times: 1, seconds: 1 } }), /Schedule/);
});

test("attempt: the body's value is done, a failing effect inside it is failed with its message; the step goes on", async () => {
  const { fake, engine, run } = setup();
  assert.deepEqual(await run(engine.attempt(function* () { yield* engine.logInfo("inside"); return 7; })), { outcome: "done", value: 7 });
  assert.deepEqual(await run(engine.attempt(function* () { yield* engine.logInfo("inside"); throw new Error("refused"); })), { outcome: "failed", reason: "refused" });
  assert.deepEqual(await run(engine.attempt(function* () { yield* engine.logInfo("inside"); throw "plain text"; })), { outcome: "failed", reason: "plain text" });
  const inStep = engine.step("merge", schema<string>(), function* () {
    const tried = yield* engine.attempt(function* () { yield* engine.logInfo("inside"); throw new Error("not mergeable"); });
    return tried.outcome === "failed" ? `read ${tried.reason}` : "merged";
  });
  assert.equal(await run(inStep), "read not mergeable");
  assert.deepEqual(fake.calls.map((c) => c.op).filter((op) => op.startsWith("T3.step")), ["T3.step"], "attempt journals nothing of its own");
});

test("agentTry: the options reach T3 as given and T3's outcome comes back untouched", async () => {
  const { fake, engine, run } = setup();
  const options = { brief: "do it", returns: schema<string>(), title: "implement", timeout: "30m", runtimeMode: "full-access" as const };
  fake.script.agent = { outcome: "done", value: "result", thread: {} as never };
  assert.deepEqual(await run(engine.agentTry("implement", options)), fake.script.agent);
  assert.deepEqual(fake.calls, [{ op: "T3.agent.try", args: ["implement", options] }]);
  fake.script.agent = { outcome: "failed", reason: "agent crashed" };
  assert.deepEqual(await run(engine.agentTry("implement", options)), { outcome: "failed", reason: "agent crashed" });
});

test("ask: an answer comes back as the answer, no answer as null", async () => {
  const { fake, engine, run } = setup();
  const options = {
    title: "Approve?", kind: "approval", timeout: "1h", data: { x: 1 },
    choices: [{ value: "yes", description: "go on" }, { value: "no", description: "stop", requireReason: true }],
  };
  fake.script.answer = some({ choice: "no", reason: "too risky" });
  assert.deepEqual(await run(engine.ask("approve", options)), { choice: "no", reason: "too risky" });
  fake.script.answer = none;
  assert.equal(await run(engine.ask("approve", options)), null);
  assert.deepEqual(fake.calls[0], { op: "T3.ask", args: ["approve", options] });
});

test("wait: a signal is true, the timeout false, and the wait is on the channel with a null payload", async () => {
  const { fake, engine, run } = setup();
  fake.script.waited = some(null);
  assert.equal(await run(engine.wait("pause", { channel: "cf-pause", timeout: "10m" })), true);
  fake.script.waited = none;
  assert.equal(await run(engine.wait("pause", { channel: "cf-pause", timeout: "10m" })), false);
  assert.deepEqual(fake.calls[0], { op: "T3.wait", args: ["pause", { channel: "cf-pause", timeout: "10m", returns: NULL_SCHEMA }] });
});

test("the plain calls reach T3 with their arguments: sleep, title, tags, log line, signalAll", async () => {
  const { fake, engine, run } = setup();
  fake.script.signalled = 3;
  await run(engine.sleep("nap", "5m"));
  await run(engine.title("T-1 something"));
  await run(engine.tags(["repo:app", "task:T-1"]));
  await run(engine.logInfo("hello"));
  assert.equal(await run(engine.signalAll("cf-pause")), 3);
  assert.deepEqual(fake.calls, [
    { op: "T3.sleep", args: ["nap", "5m"] },
    { op: "T3.title", args: ["T-1 something"] },
    { op: "T3.tags", args: [["repo:app", "task:T-1"]] },
    { op: "Effect.logInfo", args: ["hello"] },
    { op: "T3.signalAll", args: [{ channel: "cf-pause" }, null] },
  ]);
});

test("stop ends the run with its reason", async () => {
  const { fake, engine, run } = setup();
  await assert.rejects(run(engine.stop("held")), (e: unknown) => e instanceof StoppedRun && e.message === "held");
  assert.deepEqual(fake.calls, [{ op: "T3.stop", args: ["held"] }]);
});

test("skip ends the run as skipped with its reason", async () => {
  const { fake, engine, run } = setup();
  await assert.rejects(run(engine.skip("idle")), (e: unknown) => e instanceof SkippedRun && e.message === "idle");
  assert.deepEqual(fake.calls, [{ op: "T3.skip", args: ["idle"] }]);
});

test("promise: the dependency runs when the effect runs, not before, and its value comes back", async () => {
  const { engine, run } = setup();
  let ran = 0;
  const effect = engine.promise(async () => ++ran);
  assert.equal(ran, 0);
  assert.equal(await run(effect), 1);
});

test("store entry: empty is null, a set value is read back, update sees the current value and returns the new one", async () => {
  const { fake, engine, run } = setup();
  const returns = schema<{ n: number }>();
  const entry = engine.store.entry("counter", returns);
  assert.deepEqual(fake.calls, [{ op: "T3.store.entry", args: ["counter", returns] }]);
  assert.equal(await run(entry.get), null);
  const seen: unknown[] = [];
  assert.deepEqual(await run(entry.update((cur) => { seen.push(cur); return { n: 1 }; })), { n: 1 });
  await run(entry.set({ n: 5 }));
  assert.deepEqual(await run(entry.get), { n: 5 });
  assert.deepEqual(await run(entry.update((cur) => { seen.push(cur); return { n: (cur?.n ?? 0) + 1 }; })), { n: 6 });
  assert.deepEqual(seen, [null, { n: 5 }]);
  assert.deepEqual(await run(engine.store.entry("counter", returns).get), { n: 6 }, "another handle on the key sees the same value");
});

test("runs: only the id, status and tags of each run of the workflow are kept", async () => {
  const { fake, engine, run } = setup();
  fake.script.runs = [
    { id: "r1", workflow: "cf", key: "k", title: "T-1", status: "running", detail: null, tags: ["repo:app"], startedAt: "t0", endedAt: null },
    { id: "r2", workflow: "cf", key: null, title: "T-2", status: "done", detail: "ok", tags: [], startedAt: "t1", endedAt: "t2" },
  ];
  assert.deepEqual(await run(engine.runs("cf")), [{ id: "r1", status: "running", tags: ["repo:app"] }, { id: "r2", status: "done", tags: [] }]);
  assert.deepEqual(fake.calls, [{ op: "T3.runs", args: [{ workflow: "cf" }] }]);
});

test("pullRequests.act passes the PR, the action and the merge method on", async () => {
  const { fake, pullRequests, run } = setup();
  const pr = { project: "app", url: "https://github.com/acme/app/pull/7" };
  await run(pullRequests.act(pr, "merge", { mergeMethod: "squash" }));
  await run(pullRequests.act(pr, "ready"));
  assert.deepEqual(fake.calls, [
    { op: "T3.pullRequests.act", args: [pr, "merge", { mergeMethod: "squash" }] },
    { op: "T3.pullRequests.act", args: [pr, "ready", undefined] },
  ]);
});

test("pullRequests.waitForChecks: waits until the checks settle; the state and checks come back, a timeout is null", async () => {
  const { fake, pullRequests, run } = setup();
  const pr = { project: "app", url: "https://github.com/acme/app/pull/7" };
  fake.script.standing = some({ state: "OPEN", checks: "failing", mergeability: "mergeable", url: pr.url });
  assert.deepEqual(await run(pullRequests.waitForChecks("checks", pr, "30m")), { state: "OPEN", checks: "failing" });
  fake.script.standing = none;
  assert.equal(await run(pullRequests.waitForChecks("checks", pr, "30m")), null);
  assert.deepEqual(fake.calls[0], { op: "T3.pullRequests.wait", args: ["checks", pr, { until: "checks", timeout: "30m" }] });
});

test("effectOf: the flow runs as one effect, its effects in order, when the effect runs", async () => {
  const { fake, engine, effectOf } = setup();
  let started = false;
  const effect = effectOf(function* () {
    started = true;
    yield* engine.title("first");
    const answered = yield* engine.signalAll("chan");
    yield* engine.title(`second ${answered}`);
    return "done";
  });
  assert.equal(started, false);
  assert.equal(await runEffect(effect), "done");
  assert.deepEqual(fake.calls.map((c) => [c.op, c.args[0]]), [["T3.title", "first"], ["T3.signalAll", { channel: "chan" }], ["T3.title", "second 0"]]);
});

test("effectOf: a try/catch around a failing effect does not catch it, the effect fails; engine.attempt catches it", async () => {
  const { engine, effectOf, run } = setup();
  let isCatchRun = false;
  const tryCatch = effectOf(function* () {
    try {
      yield* engine.stop("inner");
    } catch {
      isCatchRun = true;
      return "caught";
    }
    return "not reached";
  });
  await assert.rejects(runEffect(tryCatch), /inner/);
  assert.equal(isCatchRun, false);
  assert.deepEqual(await run(engine.attempt(function* () { yield* engine.stop("inner"); return 1; })), { outcome: "failed", reason: "inner" });
  assert.deepEqual(await run(engine.attempt(function* () { yield* engine.title("ok"); return 1; })), { outcome: "done", value: 1 });
});
