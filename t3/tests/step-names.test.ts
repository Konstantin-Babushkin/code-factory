// The ordered step names and kinds of each live cf version (cf@5, cf@6) on the fake engine: a rename, a reorder or a
// retyped step of a version that still has runs shows up here as a diff the commit must make on purpose
// (AGENTS.md "never rename, reorder or re-type a live version's steps"). After an intended change run
// `UPDATE_SNAPSHOT=1 node --test t3/tests/step-names.test.ts` and commit the new snapshot with it. A snapshot of a
// version that is no longer registered is deleted with it.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import { answer, baseConfig, done, failed, runScenario, yoloConfig } from "./fakes/scenario.ts";

const LIVE_VERSIONS: ReadonlyArray<number> = [5, 6];
const snapshotOf = (version: number): URL => new URL(`./snapshots/cf@${version}.steps.json`, import.meta.url);
const withLive = { ...yoloConfig, postMerge: { command: "scripts/live-check", timeoutMinutes: 30 } };

const recorded = async (version: number): Promise<Record<string, ReadonlyArray<string>>> => {
  const happy = await runScenario({ version, config: withLive, task: { id: undefined } });
  // The path of a real cf@4 run (T-0145): a rebase conflict in the first round, a failed acceptance, a second round.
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

for (const version of LIVE_VERSIONS) {
  test(`the step names and kinds of cf@${version} equal the committed snapshot`, async () => {
    const actual = await recorded(version);
    if (process.env.UPDATE_SNAPSHOT === "1") writeFileSync(snapshotOf(version), `${JSON.stringify(actual, null, 2)}\n`);
    assert.deepEqual(actual, JSON.parse(readFileSync(snapshotOf(version), "utf8")),
      `cf@${version} steps changed: a live version must keep its steps; change the body only under a new version, then update the snapshot`);
  });

  test(`the recorded paths of cf@${version} really are the happy path and a changes round`, async () => {
    const names = await recorded(version);
    assert.equal(names["yolo-happy-path"].filter((s) => s.startsWith("fix-")).length, 0);
    assert.ok(names["yolo-changes-round"].includes("fix-rebase-1-1-1:agent") && names["yolo-changes-round"].includes("fix-accept-1-1:agent"));
    assert.ok(names["human-gate-changes-round"].includes("fix-human-1:agent"));
  });
}

test("cf@6 is cf@5 plus the red-check steps, nothing else", async () => {
  const [v5, v6] = [await recorded(5), await recorded(6)];
  for (const path of Object.keys(v5)) {
    assert.deepEqual(v6[path].filter((s) => !s.startsWith("red-check-")), v5[path], path);
    assert.ok(v6[path].some((s) => /^red-check-\d+-\d+-\d+:step$/.test(s)), `${path} has a red-check step`);
  }
});
