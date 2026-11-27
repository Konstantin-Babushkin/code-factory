// The ordered step names and kinds of the live cf version (cf@6) on the fake engine: a rename, a reorder or a
// retyped step of a version that still has runs shows up here as a diff the commit must make on purpose
// (AGENTS.md "never rename, reorder or re-type a live version's steps"). After an intended change run
// `UPDATE_SNAPSHOT=1 node --test t3/tests/step-names.test.ts` and commit the new snapshot with it. A snapshot of a
// version that is no longer registered is deleted with it.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import { answer, baseConfig, done, failed, runScenario, yoloConfig } from "./fakes/scenario.ts";

const snapshot = new URL("./snapshots/cf@6.steps.json", import.meta.url);
const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };

const recorded = async (): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await runScenario({ config: withLive, task: { id: undefined } });
  // The path of a real run (T-0145): a rebase conflict in the first round, a failed acceptance, a second round.
  const changesRound = await runScenario({
    config: withLive,
    task: { id: undefined },
    agents: [[/^accept-1-1$/, () => done(failed)]],
    setup: (w) => { w.rebases = [{ ok: false, onto: "base", detail: "src/a.ts" }]; },
  });
  const humanGate = await runScenario({
    config: baseConfig, task: { id: undefined }, asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "again") : answer("merge"))]],
  });
  return { "yolo-happy-path": happy.steps, "yolo-changes-round": changesRound.steps, "human-gate-changes-round": humanGate.steps };
};

test("the step names and kinds of cf@6 equal the committed snapshot", async () => {
  const actual = await recorded();
  if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshot, `${JSON.stringify(actual, null, 2)}\n`);
  assert.deepEqual(actual, JSON.parse(readFileSync(snapshot, "utf8")),
    "cf@6 steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot");
});

test("the recorded paths of cf@6 really are the happy path and a changes round", async () => {
  const names = await recorded();
  assert.equal(names["yolo-happy-path"].filter((s) => s.startsWith("fix-")).length, 0);
  assert.ok(names["yolo-changes-round"].includes("fix-rebase-1-1-1:agent") && names["yolo-changes-round"].includes("fix-accept-1-1:agent"));
  assert.ok(names["human-gate-changes-round"].includes("fix-human-1:agent"));
  assert.ok(names["yolo-happy-path"].some((s) => /^red-check-\d+-\d+-\d+:step$/.test(s)), "the happy path has a red-check step");
});
