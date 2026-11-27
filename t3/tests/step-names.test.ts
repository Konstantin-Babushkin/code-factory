// The ordered step names and kinds of the live cf versions (cf@6, cf@7) on the fake engine: a rename, a reorder or a
// retyped step of a version that still has runs shows up here as a diff the commit must make on purpose
// (AGENTS.md "never rename, reorder or re-type a live version's steps"). After an intended change run
// `UPDATE_SNAPSHOT=1 node --test t3/tests/step-names.test.ts` and commit the new snapshot with it. A snapshot of a
// version that is no longer registered is deleted with it. cf@7 with the runtime switch off has the steps of cf@6;
// its own snapshot holds the runtime paths.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import { webModel } from "./fakes/world.ts";
import { answer, baseConfig, done, failed, runScenario, yoloConfig } from "./fakes/scenario.ts";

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
const recordedRuntime = async (): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await runScenario({ version: 7, config: withRuntime, task: { id: undefined } });
  const ups = ["fails", "ok"] as const;
  let call = 0;
  const startFailedRound = await runScenario({ version: 7, config: withRuntime, task: { id: undefined }, runtime: { up: () => ups[call++] } });
  const lockWait = await runScenario({
    version: 7, config: withRuntime, task: { id: undefined },
    runtime: { model: (p) => webModel(p, { publishedPorts: [{ hostPort: "8080", containerPort: 8080, protocol: "tcp" }] }) },
    setup: (_w, engine) => { engine.otherRuns.push({ id: "run:first", status: "running", tags: [] }); engine.store.set("cf/runtime-lock/app", "run:first"); },
    waits: [[/^rt-lock-1-1-1\/wait$/, () => true]],
  });
  assert.equal(lockWait.outcome.status, "waiting");
  return { "runtime-happy-path": happy.steps, "runtime-start-failed-round": startFailedRound.steps, "runtime-lock-wait": lockWait.steps };
};

test("the step names and kinds of cf@6 equal the committed snapshot", async () => {
  const actual = await recorded(6);
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(6), `${JSON.stringify(actual, null, 2)}\n`);
  assert.deepEqual(actual, JSON.parse(readFileSync(snapshotOf(6), "utf8")),
    "cf@6 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
});

test("the step names and kinds of cf@7 equal the committed snapshot: the runtime-off paths are cf@6's, then the runtime paths", async () => {
  const actual = { ...(await recorded(7)), ...(await recordedRuntime()) };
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
