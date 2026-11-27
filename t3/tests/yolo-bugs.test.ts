// The four bugs YOLO runs hit on 2026-11-26, each found by a live run and now a scenario (docs/design/cf-ports.md
// 4a.4): with the fix reverted the scenario fails, with it the scenario passes. Each scenario states the outcome a
// person would see, not how the code gets there.
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { duplicateWorkflows, latestRegistered, missingWorkflows, registerSince } from "../workflows/lib/livecheck.ts";
import * as policy from "../workflows/lib/policy.ts";
import { parseLogEvents } from "../workflows/lib/ports/t3log.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { createGitHub } from "../workflows/lib/ports/github.ts";
import type { PullRequestEffects } from "../workflows/lib/ports/engine.ts";
import { createHost } from "../workflows/lib/ports/host.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { Fx, FakeClock, NO_SCHEMAS, bareEngine } from "./fakes/engine.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { fixtureGh } from "./fakes/gh-fixtures.ts";
import { FakeGit } from "./fakes/git.ts";
import { runScenario, yoloConfig } from "./fakes/scenario.ts";

const noServerPath = createShell({ policy, serverPath: undefined });
const noGitHub = new FakeGitHub(new FakeClock());
const host = createHost({ log: () => {} });
const noEffects: PullRequestEffects = {
  act: () => new Fx(async () => { throw new Error("no pull request action expected"); }),
  waitForChecks: () => new Fx(async () => { throw new Error("no checks wait expected"); }),
};
const CONFLICT_REFUSAL = "Pull request is not mergeable: merge conflicts";

test("#81 merge conflict: a YOLO merge GitHub refuses for a conflict is rebased in a fix round and then merges, it does not stop at a person", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.github.refusals = [CONFLICT_REFUSAL];
      w.github.mergeStates = [{ mergeability: "conflicting", mergeStatus: "dirty" }];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged");
  assert.equal(r.world.github.mergeAttempts.length, 2);
  assert.equal(r.world.merged().length, 1);
  assert.deepEqual(r.engine.asked, []);
  assert.equal(r.world.pushes.length, 2, "the rebased branch is pushed before the second merge");
  assert.ok(r.steps.includes("rebase-20001-1-1:step"), "the conflict round is its own cycle, clear of the other rounds");
});

test("#81 PATH: a configured command run through the login shell still finds what is only on the server's PATH", async () => {
  const dir = mkdtempSync(join(tmpdir(), "cf-path-"));
  const home = join(dir, "home");
  const bin = join(dir, "server-bin");
  const work = join(dir, "work");
  for (const d of [home, bin, work]) mkdirSync(d);
  writeFileSync(join(bin, "t3-like-tool"), "#!/bin/sh\necho tool-found\n");
  chmodSync(join(bin, "t3-like-tool"), 0o755);
  // what /etc/profile does on the factory host: the login shell starts again from a fixed PATH
  writeFileSync(join(home, ".profile"), "PATH=/usr/bin:/bin\nexport PATH\n");
  const savedHome = process.env.HOME;
  process.env.HOME = home;
  try {
    const ops = createRepoOps({ policy, git: new FakeGit(), shell: createShell({ policy, serverPath: `${bin}:/usr/bin:/bin` }), github: noGitHub, host });
    const check = await ops.git.e2e(work, "t3-like-tool");
    assert.equal(check.ok, true, check.tail);
    assert.match(check.tail, /tool-found/);
    const without = createRepoOps({ policy, git: new FakeGit(), shell: noServerPath, github: noGitHub, host });
    assert.equal((await without.git.e2e(work, "t3-like-tool")).ok, false, "the same command is lost without the server PATH");
  } finally {
    if (savedHome === undefined) delete process.env.HOME;
    else process.env.HOME = savedHome;
    rmSync(dir, { recursive: true, force: true });
  }
});

test("#82 UNKNOWN mergeability: a refusal that says 'merge conflicts' while GitHub still has not computed mergeability is a conflict round", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.github.refusals = [CONFLICT_REFUSAL];
      w.github.mergeStates = [{ mergeability: "unknown", mergeStatus: "unknown" }];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.world.merged().length, 1);
  assert.equal(r.world.github.mergeAttempts.length, 2);
  assert.deepEqual(r.engine.asked, []);
});

test("#82 UNKNOWN mergeability: an UNKNOWN read with a refusal that is not about conflicts goes to a person", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.github.refusals = ["Base branch policy prohibits the merge"];
      w.github.mergeStates = [{ mergeability: "unknown", mergeStatus: "unknown" }];
    },
  });
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.equal(r.world.merged().length, 0);
});

test("#82 UNKNOWN mergeability: the PR state is read again until GitHub knows whether it merges", async () => {
  const prUrl = "https://github.com/acme/app/pull/7";
  const readsOf = (sequence: ReadonlyArray<string>) => {
    const { gh, calls } = fixtureGh({ scenes: [], viewSequence: { [prUrl]: sequence } });
    const pauses: number[] = [];
    const port = createGitHub({ policy, effects: noEffects, engine: bareEngine().engine, schemas: NO_SCHEMAS, gh, pause: async (seconds) => { pauses.push(seconds); } });
    return { port, pauses, views: () => calls.filter((c) => c[0] === "pr" && c[1] === "view").length };
  };
  const pr = { project: "/repo", url: prUrl };
  const unknown = "view-open-unknown.json";

  const settles = readsOf([unknown, unknown, "view-conflicting-changes-requested.json"]);
  assert.deepEqual(await settles.port.explainMergeRefusal(pr, "Pull request is not mergeable"), { kind: "conflict" });
  assert.equal(settles.views(), 3);
  assert.deepEqual(settles.pauses, [10, 10]);

  const stuck = readsOf([unknown]);
  assert.deepEqual(await stuck.port.explainMergeRefusal(pr, "Pull request has merge conflicts"), { kind: "conflict" }, "still unknown after six reads: the refusal text decides");
  assert.equal(stuck.views(), 6);
  assert.equal(stuck.pauses.length, 5);

  const other = readsOf([unknown]);
  assert.equal((await other.port.explainMergeRefusal(pr, "Base branch policy prohibits the merge")).kind, "failed");
});

// ---------- #88: live-check waits for a reload that never comes ----------

const registration = (iso: string, workflows: string[]): string =>
  JSON.stringify({
    type: "effect-span",
    events: [{
      name: JSON.stringify(["Workflows registered", { directory: "/w", workflows }], null, 2),
      timeUnixNano: `${BigInt(Date.parse(iso)) * 1000000n}`,
    }],
  });
const EXPECTED = ["cf-debt@1", "cf-watch@1", "cf@5", "cf@6"];
const logOfOldDeploy = registration("2026-11-26T10:00:00Z", EXPECTED);
const deployedAt = Date.parse("2026-11-26T12:00:00Z");

// What live-check.sh does after a deploy: from when does a registration event count, and is every workflow in it.
const check = (log: string, beforeHash: string, afterHash: string): { isWaiting: boolean; missing: ReadonlyArray<string> } => {
  const event = latestRegistered(parseLogEvents(log), registerSince(beforeHash, afterHash, deployedAt));
  return event === null ? { isWaiting: true, missing: EXPECTED } : { isWaiting: false, missing: missingWorkflows(EXPECTED, event.workflows) };
};

test("#88 live-check: a deploy that leaves the workflow files byte-identical gets no new registration event, the latest one stands", () => {
  assert.deepEqual(check(logOfOldDeploy, "same-hash", "same-hash"), { isWaiting: false, missing: [] });
  assert.deepEqual(duplicateWorkflows(EXPECTED), []);
});

test("#88 live-check: a deploy that changes the files waits for the event that follows it, and ignores older ones", () => {
  assert.equal(check(logOfOldDeploy, "hash-before", "hash-after").isWaiting, true);
  const afterReload = `${logOfOldDeploy}\n${registration("2026-11-26T12:00:05Z", ["cf@5", "cf@6", "cf-debt@1"])}`;
  assert.deepEqual(check(afterReload, "hash-before", "hash-after"), { isWaiting: false, missing: ["cf-watch@1"] });
  const complete = `${afterReload}\n${registration("2026-11-26T12:00:09Z", EXPECTED)}`;
  assert.deepEqual(check(complete, "hash-before", "hash-after"), { isWaiting: false, missing: [] });
});
