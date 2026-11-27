// The ordered step names and kinds of the live cf versions (cf@6, cf@7, cf@8) on the fake engine: a rename, a reorder or a
// retyped step of a version that still has runs shows up here as a diff the commit must make on purpose
// (AGENTS.md "never rename, reorder or re-type a live version's steps"). After an intended change run
// `UPDATE_SNAPSHOT=1 node --test t3/tests/step-names.test.ts` and commit the new snapshot with it. A snapshot of a
// version that is no longer registered is deleted with it. cf@8 (L62) merges in one step: its snapshot has a refused merge and no `yolo-merge-state-<k>`. cf@7 with the runtime switch off has the steps of cf@6;
// its own snapshot holds the runtime paths.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import { webModel } from "./fakes/world.ts";
import { answer, baseConfig, done, failed, livePassed, runScenario, yoloConfig } from "./fakes/scenario.ts";

const snapshotOf = (version: number): URL => new URL(`./snapshots/cf@${version}.steps.json`, import.meta.url);
const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };
const runtimeBlock = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };
const withRuntime = { ...withLive, runtime: runtimeBlock };

const recorded = async (version: number): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await runScenario({ version, config: withLive, task: { id: undefined } });
  // The path of a real run (T-0145): a rebase conflict in the first round, a failed acceptance, a second round.
  const changesRound = await runScenario({
    version,
    config: withLive,
    task: { id: undefined },
    agents: [[/^accept-1-1$/, () => done(failed)]],
    setup: (w) => { w.rebases = [{ ok: false, onto: "base", detail: "src/a.ts" }]; },
  });
  const humanGate = await runScenario({
    version, config: baseConfig, task: { id: undefined }, asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "again") : answer("merge"))]],
  });
  return { "yolo-happy-path": happy.steps, "yolo-changes-round": changesRound.steps, "human-gate-changes-round": humanGate.steps };
};

// The runtime paths of cf@7: the stack around the acceptance agent, a product that does not start once, a lock that is waited for.
const recordedRuntime = async (version: number): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await runScenario({ version, config: withRuntime, task: { id: undefined } });
  const ups = ["fails", "ok"] as const;
  let call = 0;
  const startFailedRound = await runScenario({ version, config: withRuntime, task: { id: undefined }, runtime: { up: () => ups[call++] ?? "ok" } });
  const lockWait = await runScenario({
    version, config: withRuntime, task: { id: undefined },
    runtime: { model: (p) => webModel(p, { publishedPorts: [{ hostPort: "8080", containerPort: 8080, protocol: "tcp" }] }) },
    setup: (_w, engine) => { engine.otherRuns.push({ id: "run:first", status: "running", tags: [] }); engine.store.set("cf/runtime-lock/app", "run:first"); },
    waits: [[/^rt-lock-1-1-1\/wait$/, () => true]],
  });
  assert.equal(lockWait.outcome.status, "waiting");
  // The post-merge live check (L61 task 4): the same steps on the three merge paths, a broken base (revert PR, hold), a base nobody could judge.
  const humanMerge = await runScenario({
    version, config: { ...baseConfig, runtime: runtimeBlock }, task: { id: undefined }, asks: [[/^human-/, () => answer("merge")]],
  });
  const mergedOnGitHub = await runScenario({
    version, config: withRuntime, task: { id: undefined }, setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; },
  });
  const broken = await runScenario({
    version, config: withRuntime, task: { id: undefined },
    agents: [[/^live-check$/, () => done({ ...livePassed, isLive: { met: false, evidence: "gone" } })]],
  });
  const cannotJudge = await runScenario({ version, config: withRuntime, task: { id: undefined }, setup: (w) => { w.liveRoot = null; } });
  return {
    "runtime-happy-path": happy.steps, "runtime-start-failed-round": startFailedRound.steps, "runtime-lock-wait": lockWait.steps,
    "runtime-human-merge": humanMerge.steps, "runtime-merged-on-github": mergedOnGitHub.steps,
    "runtime-post-merge-broken": broken.steps, "runtime-post-merge-cannot-judge": cannotJudge.steps,
  };
};

test("the step names and kinds of cf@6 equal the committed snapshot", async () => {
  const actual = await recorded(6);
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(6), `${JSON.stringify(actual, null, 2)}\n`);
  assert.deepEqual(actual, JSON.parse(readFileSync(snapshotOf(6), "utf8")),
    "cf@6 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
});

test("the step names and kinds of cf@7 equal the committed snapshot: the runtime-off paths are cf@6's, then the runtime paths", async () => {
  const actual = { ...(await recorded(7)), ...(await recordedRuntime(7)) };
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(7), `${JSON.stringify(actual, null, 2)}\n`);
  assert.deepEqual(actual, JSON.parse(readFileSync(snapshotOf(7), "utf8")),
    "cf@7 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
});

test("a cf@7 run with the runtime switch off has the step names of a cf@6 run of the same scenario", async () => {
  assert.deepEqual(await recorded(7), await recorded(6));
});

test("the recorded paths of cf@6 really are the happy path and a changes round", async () => {
  const names = await recorded(6);
  assert.equal(names["yolo-happy-path"].filter((s) => s.startsWith("fix-")).length, 0);
  assert.ok(names["yolo-changes-round"].includes("fix-rebase-1-1-1:agent") && names["yolo-changes-round"].includes("fix-accept-1-1:agent"));
  assert.ok(names["human-gate-changes-round"].includes("fix-human-1:agent"));
  assert.ok(names["yolo-happy-path"].some((s) => /^red-check-\d+-\d+-\d+:step$/.test(s)), "the happy path has a red-check step");
});

// The merge paths other than the two the snapshots hold: a merge seen on GitHub, with the runtime off, is cf@6's path to the step.
test("with the runtime off, the merged-on-GitHub paths and the human merge path of cf@7 are cf@6's, and run no post-merge step", async () => {
  const paths = async (version: number): Promise<Record<string, ReadonlyArray<string>>> => {
    const yoloMerged = await runScenario({ version, config: withLive, task: { id: undefined }, setup: (w) => { w.github.standings = [{ state: "MERGED", checks: "none" }]; } });
    const humanMerged = await runScenario({
      version, config: baseConfig, task: { id: undefined }, asks: [[/^human-/, () => null]], setup: (w) => { w.github.polls = [{ state: "merged", changesRequested: null }]; },
    });
    const humanMerge = await runScenario({ version, config: baseConfig, task: { id: undefined }, asks: [[/^human-/, () => answer("merge")]] });
    return { yoloMerged: yoloMerged.steps, humanMerged: humanMerged.steps, humanMerge: humanMerge.steps };
  };
  const seven = await paths(7);
  assert.deepEqual(seven, await paths(6));
  assert.equal(seven.yoloMerged.at(-1), "yolo-checks-1:wait");
  assert.deepEqual(seven.humanMerged.slice(-2), ["human-1:ask", "pr-poll-1:step"]);
  assert.deepEqual(seven.humanMerge.slice(-2), ["ready-1:step", "merge-1:step"]);
  for (const steps of Object.values(seven)) assert.ok(!steps.some((s) => s.startsWith("pm-") || s.startsWith("rt-")), steps.join(" "));
});

test("with the runtime on, the post-merge check replaces yolo-live and its revert steps, and the runtime-off path keeps the revert steps of cf@6", async () => {
  const on = await runScenario({ version: 7, config: withRuntime, task: { id: undefined } });
  assert.ok(!on.steps.some((s) => s.startsWith("yolo-live")));
  const off = await runScenario({
    version: 7, config: withLive, task: { id: undefined }, setup: (w) => { w.lives = [{ ok: false, head: "h", tail: "broken" }]; },
  });
  assert.deepEqual(off.steps.slice(-4), ["yolo-live:step", "yolo-revert:step", "yolo-revert-find:step", "yolo-hold:step"]);
});

// A refused merge, the one path where cf@8 differs from cf@7: the verdict is read inside `yolo-merge-<k>`.
const recordedMergeConflict = async (): Promise<Record<string, ReadonlyArray<string>>> => {
  const conflict = await runScenario({
    version: 8, config: withLive, task: { id: undefined },
    setup: (w) => {
      w.github.refusals = ["merge conflicts"];
      w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
    },
  });
  return { "yolo-merge-conflict": conflict.steps };
};

test("the step names and kinds of cf@8 equal the committed snapshot: cf@7's paths with the merge in one step", async () => {
  const actual = { ...(await recorded(8)), ...(await recordedMergeConflict()), ...(await recordedRuntime(8)) };
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(8), `${JSON.stringify(actual, null, 2)}\n`);
  const committed = JSON.parse(readFileSync(snapshotOf(8), "utf8")) as Record<string, ReadonlyArray<string>>;
  assert.deepEqual(actual, committed, "cf@8 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
  assert.ok(!JSON.stringify(committed).includes("yolo-merge-state"), "cf@8 has no yolo-merge-state step");
});
