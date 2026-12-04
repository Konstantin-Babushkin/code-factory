// The ordered step names and kinds of cf@8 to cf@11 (the registered versions, L72, L75, L83, L84), on the fake engine: a rename, a reorder or a
// retyped step of a version that still has runs shows up here as a diff the commit must make on purpose
// (AGENTS.md "never rename, reorder or re-type a live version's steps"). After an intended change run
// `UPDATE_SNAPSHOT=1 node --test t3/tests/step-names.test.ts` and commit the new snapshot with it. A snapshot of a
// version that is no longer registered is deleted with it. cf@8 (L62) merges in one step: its snapshot has a refused merge and no `yolo-merge-state-<k>`.
// The snapshot holds the runtime-off paths and the runtime paths. cf@9 (L75) with `holdSlotWhenBlocked` on has the steps of cf@8 on every one
// of them; with it off it adds the slot steps around the spec gate, the plan gate and the failed-step ask (its snapshot has both).
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import { webModel } from "./fakes/world.ts";
import { answer, baseConfig, done, failed, failedAgent, livePassed, runScenario, yoloConfig, type ScenarioOptions } from "./fakes/scenario.ts";
import { stepClassOf } from "../workflows/lib/policy.ts";
import type { Cfg } from "../workflows/lib/pipeline.ts";

const snapshotOf = (version: number): URL => new URL(`./snapshots/cf@${version}.steps.json`, import.meta.url);
const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };
const runtimeBlock = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };
const withRuntime = { ...withLive, runtime: runtimeBlock };

// A scenario on one version of the pipeline, with `holdSlotWhenBlocked` set the way the recording wants it.
type Run = (opts: ScenarioOptions & { readonly config: Cfg }) => ReturnType<typeof runScenario>;
const runOn = (version: number, holdSlotWhenBlocked: boolean): Run => (opts) =>
  runScenario({ ...opts, version, config: { ...opts.config, holdSlotWhenBlocked } });

const recorded = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await run({ config: withLive, task: { id: undefined } });
  // The path of a real run (T-0145): a rebase conflict in the first round, a failed acceptance, a second round.
  const changesRound = await run({
    config: withLive,
    task: { id: undefined },
    agents: [[/^accept-1-1$/, () => done(failed)]],
    setup: (w) => { w.rebases = [{ ok: false, onto: "base", detail: "src/a.ts" }]; },
  });
  const humanGate = await run({
    config: baseConfig, task: { id: undefined }, asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "again") : answer("merge"))]],
  });
  return { "yolo-happy-path": happy.steps, "yolo-changes-round": changesRound.steps, "human-gate-changes-round": humanGate.steps };
};

// The runtime paths: the stack around the acceptance agent, a product that does not start once, a lock that is waited for.
const recordedRuntime = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await run({ config: withRuntime, task: { id: undefined } });
  const ups = ["fails", "ok"] as const;
  let call = 0;
  const startFailedRound = await run({ config: withRuntime, task: { id: undefined }, runtime: { up: () => ups[call++] ?? "ok" } });
  const lockWait = await run({
    config: withRuntime, task: { id: undefined },
    runtime: { model: (p) => webModel(p, { publishedPorts: [{ hostPort: "8080", containerPort: 8080, protocol: "tcp" }] }) },
    setup: (_w, engine) => { engine.otherRuns.push({ id: "run:first", status: "running", tags: [] }); engine.store.set("cf/runtime-lock/app", "run:first"); },
    waits: [[/^rt-lock-1-1-1\/wait$/, () => true]],
  });
  assert.equal(lockWait.outcome.status, "waiting");
  // The post-merge live check (L61 task 4): the same steps on the three merge paths, a broken base (revert PR, hold), a base nobody could judge.
  const humanMerge = await run({
    config: { ...baseConfig, runtime: runtimeBlock }, task: { id: undefined }, asks: [[/^human-/, () => answer("merge")]],
  });
  const mergedOnGitHub = await run({
    config: withRuntime, task: { id: undefined }, setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; },
  });
  const broken = await run({
    config: withRuntime, task: { id: undefined },
    agents: [[/^live-check$/, () => done({ ...livePassed, isLive: { met: false, evidence: "gone" } })]],
  });
  const cannotJudge = await run({ config: withRuntime, task: { id: undefined }, setup: (w) => { w.liveRoot = null; } });
  return {
    "runtime-happy-path": happy.steps, "runtime-start-failed-round": startFailedRound.steps, "runtime-lock-wait": lockWait.steps,
    "runtime-human-merge": humanMerge.steps, "runtime-merged-on-github": mergedOnGitHub.steps,
    "runtime-post-merge-broken": broken.steps, "runtime-post-merge-cannot-judge": cannotJudge.steps,
  };
};

test("the recorded paths really are the happy path and a changes round", async () => {
  const names = await recorded(runOn(8, false));
  assert.equal(names["yolo-happy-path"].filter((s) => s.startsWith("fix-")).length, 0);
  assert.ok(names["yolo-changes-round"].includes("fix-rebase-1-1-1:agent") && names["yolo-changes-round"].includes("fix-accept-1-1:agent"));
  assert.ok(names["human-gate-changes-round"].includes("fix-human-1:agent"));
  assert.ok(names["yolo-happy-path"].some((s) => /^red-check-\d+-\d+-\d+:step$/.test(s)), "the happy path has a red-check step");
});

// The merge paths other than the two the snapshot holds: with the runtime off, a merge seen on GitHub and a person's merge run no runtime step.
test("with the runtime off, the merged-on-GitHub paths and the human merge path run no post-merge step", async () => {
  const yoloMerged = await runScenario({ config: withLive, task: { id: undefined }, setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; } });
  const humanMerged = await runScenario({
    config: baseConfig, task: { id: undefined }, asks: [[/^human-/, () => null]], setup: (w) => { w.github.polls = [{ state: "merged", changesRequested: null }]; },
  });
  const humanMerge = await runScenario({ config: baseConfig, task: { id: undefined }, asks: [[/^human-/, () => answer("merge")]] });
  const paths = { yoloMerged: yoloMerged.steps, humanMerged: humanMerged.steps, humanMerge: humanMerge.steps };
  assert.equal(paths.yoloMerged.at(-1), "yolo-checks-1:wait");
  assert.deepEqual(paths.humanMerged.slice(-2), ["human-1:ask", "pr-poll-1:step"]);
  assert.deepEqual(paths.humanMerge.slice(-2), ["ready-1:step", "merge-1:step"]);
  for (const steps of Object.values(paths)) assert.ok(!steps.some((s) => s.startsWith("pm-") || s.startsWith("rt-")), steps.join(" "));
});

test("with the runtime on, the post-merge check replaces yolo-live and its revert steps, and the runtime-off path keeps the revert steps", async () => {
  const on = await runScenario({ config: withRuntime, task: { id: undefined } });
  assert.ok(!on.steps.some((s) => s.startsWith("yolo-live")));
  const off = await runScenario({
    config: withLive, task: { id: undefined }, setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "broken" }]; },
  });
  assert.deepEqual(off.steps.slice(-4), ["yolo-live:step", "yolo-revert:step", "yolo-revert-find:step", "yolo-hold:step"]);
});

// A refused merge: the verdict is read inside `yolo-merge-<k>`.
const recordedMergeConflict = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const conflict = await run({
    config: withLive, task: { id: undefined },
    setup: (w) => {
      w.github.refusals = ["merge conflicts"];
      w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
    },
  });
  return { "yolo-merge-conflict": conflict.steps };
};

const allPaths = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> =>
  ({ ...(await recorded(run)), ...(await recordedMergeConflict(run)), ...(await recordedRuntime(run)) });

test("the step names and kinds of cf@8 equal the committed snapshot: the runtime-off and runtime paths, the merge in one step", async () => {
  const actual = await allPaths(runOn(8, false));
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(8), `${JSON.stringify(actual, null, 2)}\n`);
  const committed = JSON.parse(readFileSync(snapshotOf(8), "utf8")) as Record<string, ReadonlyArray<string>>;
  assert.deepEqual(actual, committed, "cf@8 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
  assert.ok(!JSON.stringify(committed).includes("yolo-merge-state"), "cf@8 has no yolo-merge-state step");
  assert.deepEqual(await allPaths(runOn(8, true)), committed, "cf@8 ignores holdSlotWhenBlocked");
});

// The paths that ask a person before the review gate: the spec gate, the plan gate (each answered, then revised) and a failed agent step.
const recordedAsks = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const specGate = await run({
    config: { ...baseConfig, specGate: "human" }, task: { id: undefined },
    asks: [[/^spec-gate-1$/, () => answer("revise", "more")], [/^spec-gate-2$/, () => answer("approve")], [/^human-/, () => answer("merge")]],
    agents: [[/^spec-revise-1$/, () => done({ goal: "g", acceptance: ["a"], ambiguity: 0.9, questions: ["q?"], e2e: "waived: none" })]],
  });
  const planGate = await run({
    config: { ...baseConfig, planGate: "human" }, task: { id: undefined },
    asks: [[/^plan-gate-1$/, () => answer("approve")], [/^human-/, () => answer("merge")]],
  });
  const failedStep = await run({
    config: baseConfig, task: { id: undefined },
    agents: [[/^discuss$/, (call) => (call === 0 ? failedAgent("crashed") : done({ goal: "g", acceptance: ["a"], ambiguity: 0.1, questions: [], e2e: "waived: none" }))]],
    asks: [[/^discuss\/failed$/, () => answer("retry")], [/^human-/, () => answer("merge")]],
  });
  return { "spec-gate-revise-approve": specGate.steps, "plan-gate-approve": planGate.steps, "failed-step-retry": failedStep.steps };
};

test("the step names and kinds of cf@9 equal the committed snapshot; with holdSlotWhenBlocked on they are cf@8's", async () => {
  const held = runOn(9, true);
  const released = runOn(9, false);
  const actual = {
    "hold-slot": { ...(await allPaths(held)), ...(await recordedAsks(held)) },
    "free-slot": { ...(await allPaths(released)), ...(await recordedAsks(released)) },
  };
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(9), `${JSON.stringify(actual, null, 2)}\n`);
  const committed = JSON.parse(readFileSync(snapshotOf(9), "utf8")) as typeof actual;
  assert.deepEqual(actual, committed, "cf@9 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");

  const cf8 = JSON.parse(readFileSync(snapshotOf(8), "utf8")) as Record<string, ReadonlyArray<string>>;
  const heldAsCf8 = { ...(await allPaths(held)) };
  assert.deepEqual(heldAsCf8, cf8, "with holdSlotWhenBlocked on, cf@9 runs the steps of cf@8");
  assert.deepEqual(await recordedAsks(held), await recordedAsks(runOn(8, false)), "the ask paths of cf@9 with the slot held equal cf@8's");
  assert.deepEqual(await allPaths(released), cf8, "no path of cf@8 asks before the review gate, so freeing the slot adds nothing to them");
  for (const [path, steps] of Object.entries(committed["free-slot"])) {
    if (!(path in cf8)) assert.ok(steps.some((s) => s.startsWith("slot-release-")), `${path} frees the slot at its ask`);
  }
});

// The paths of cf@10 (L83) that the walkthrough steps show on: a page built, a page rendered twice badly, a repo that does not gitignore the pages,
// a YOLO run that stopped for a person.
const recordedWalkthrough = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const merge = [[/^human-/, () => answer("merge")]] as const;
  const built = await run({ config: baseConfig, task: { id: undefined }, asks: merge });
  const badRenders = await run({
    config: baseConfig, task: { id: undefined }, asks: merge,
    setup: (w) => { w.renders = [{ ok: false, reason: "a" }, { ok: false, reason: "b" }]; },
  });
  const notIgnored = await run({
    config: baseConfig, task: { id: undefined }, asks: merge, setup: (w) => { w.walkthroughIgnored = false; },
  });
  const yoloStopped = await run({
    config: yoloConfig, task: { id: undefined }, asks: merge, setup: (w) => { w.github.standings = [null]; },
  });
  return {
    "walkthrough-built": built.steps, "walkthrough-bad-renders": badRenders.steps, "walkthrough-repo-not-ignoring": notIgnored.steps,
    "walkthrough-yolo-stopped-for-human": yoloStopped.steps,
  };
};

const withoutWalkthrough = (paths: Record<string, ReadonlyArray<string>>): Record<string, ReadonlyArray<string>> =>
  Object.fromEntries(Object.entries(paths).map(([path, steps]) => [path, steps.filter((s) => !s.startsWith("walkthrough"))]));

test("the step names and kinds of cf@10 equal the committed snapshot; without its walkthrough steps they are cf@9's", async () => {
  const held = runOn(10, true);
  const released = runOn(10, false);
  const actual = {
    "hold-slot": { ...(await allPaths(held)), ...(await recordedAsks(held)), ...(await recordedWalkthrough(held)) },
    "free-slot": { ...(await allPaths(released)), ...(await recordedAsks(released)), ...(await recordedWalkthrough(released)) },
  };
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(10), `${JSON.stringify(actual, null, 2)}\n`);
  const committed = JSON.parse(readFileSync(snapshotOf(10), "utf8")) as typeof actual;
  assert.deepEqual(actual, committed, "cf@10 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");

  const cf9 = JSON.parse(readFileSync(snapshotOf(9), "utf8")) as Record<"hold-slot" | "free-slot", Record<string, ReadonlyArray<string>>>;
  for (const slot of ["hold-slot", "free-slot"] as const) {
    const shared = Object.fromEntries(Object.entries(committed[slot]).filter(([path]) => path in cf9[slot]));
    assert.deepEqual(withoutWalkthrough(shared), cf9[slot], `${slot}: cf@10 minus the walkthrough steps is cf@9`);
  }
  const steps = committed["free-slot"]["walkthrough-built"] ?? [];
  assert.ok(steps.indexOf("walkthrough-render-1-1:step") < steps.indexOf("human-1:ask") && steps.indexOf("slot-release-0:step") < steps.indexOf("walkthrough-check-1:step"), steps.join(" "));
  assert.ok(!(committed["free-slot"]["yolo-happy-path"] ?? []).some((s) => s.startsWith("walkthrough")), "a YOLO run that merges has no page");
  assert.ok((committed["free-slot"]["walkthrough-yolo-stopped-for-human"] ?? []).includes("walkthrough-render-1-1:step"));
});

// The paths of cf@11 (L84) that show the failed-step ask: an idempotent step that fails once (retried inside the step, no new step), one that
// fails on every try (ask, retry), a step that must not run twice (ask at once, retry), and a stop.
const recordedStepFailures = async (run: Run): Promise<Record<string, ReadonlyArray<string>>> => {
  const boom = (): never => { throw new Error("connection reset"); };
  const okCheck = { ok: true, reason: "verify passed", head: "head0", tail: "" };
  const retry = [[/\/failed$/, () => answer("retry")]] as const;
  const retriedInside = await run({ config: withLive, task: { id: undefined }, setup: (w) => { w.verifies = [boom, okCheck]; } });
  const askRetry = await run({
    config: withLive, task: { id: undefined }, asks: retry, setup: (w) => { w.verifies = [boom, boom, boom, boom, okCheck]; },
  });
  const onceRetry = await run({
    config: withLive, task: { id: undefined }, asks: retry, setup: (w) => { w.lives = [boom, { ok: true, head: "livehead", tail: "live ok" }]; },
  });
  const stopped = await run({
    config: withLive, task: { id: undefined }, asks: [[/\/failed$/, () => answer("stop")]], setup: (w) => { w.verifies = [boom]; },
  });
  const humanGate = await run({
    config: baseConfig, task: { id: undefined }, asks: [[/^human-1$/, () => null], [/^pr-poll-1\/failed$/, () => answer("retry")], [/^human-2$/, () => answer("merge")]],
    setup: (w) => { w.github.polls = [boom, boom, boom, boom, { state: "open", changesRequested: null }]; },
  });
  return {
    "step-failed-once-retried-inside": retriedInside.steps, "step-failed-ask-retry": askRetry.steps, "step-once-failed-ask-retry": onceRetry.steps,
    "step-failed-ask-stop": stopped.steps, "step-failed-at-review-gate": humanGate.steps,
  };
};

test("the step names and kinds of cf@11 equal the committed snapshot; without a failure they are cf@10's, and every step is in the policy's table", async () => {
  const held = runOn(11, true);
  const released = runOn(11, false);
  const happy = async (run: Run) => ({ ...(await allPaths(run)), ...(await recordedAsks(run)), ...(await recordedWalkthrough(run)) });
  const actual = {
    "hold-slot": await happy(held),
    "free-slot": await happy(released),
    "step-failures": await recordedStepFailures(released),
  };
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(11), `${JSON.stringify(actual, null, 2)}\n`);
  const committed = JSON.parse(readFileSync(snapshotOf(11), "utf8")) as typeof actual;
  assert.deepEqual(actual, committed, "cf@11 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");

  const cf10 = JSON.parse(readFileSync(snapshotOf(10), "utf8")) as Record<"hold-slot" | "free-slot", Record<string, ReadonlyArray<string>>>;
  assert.deepEqual(committed["hold-slot"], cf10["hold-slot"], "with holdSlotWhenBlocked on and no failing step, cf@11 runs the steps of cf@10");
  assert.deepEqual(committed["free-slot"], cf10["free-slot"], "with no failing step, cf@11 runs the steps of cf@10");

  const unknown = Object.values(committed).flatMap((paths) => Object.values(paths).flat())
    .filter((entry) => entry.endsWith(":step")).map((entry) => entry.slice(0, -":step".length)).filter((name) => stepClassOf(name) === null);
  assert.deepEqual([...new Set(unknown)], [], "every step of cf@11 has a class in policy.stepClassOf");

  const failures = committed["step-failures"];
  assert.ok(!(failures["step-failed-once-retried-inside"] ?? []).some((s) => s.includes("failed")), "a retry inside the step adds no step");
  const retried = failures["step-failed-ask-retry"] ?? [];
  assert.ok(retried.indexOf("slot-release-failed-verify-1-1-1:step") < retried.indexOf("verify-1-1-1/failed:ask") && retried.indexOf("verify-1-1-1/failed:ask") < retried.indexOf("slot-failed-verify-1-1-1-1:step"), retried.join(" "));
  assert.ok(!(failures["step-failed-at-review-gate"] ?? []).some((s) => s.startsWith("slot-failed-") || s.startsWith("slot-release-failed-")), "the review gate holds no slot");
});
