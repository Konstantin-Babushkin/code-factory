// The four bugs YOLO runs hit on 2026-11-26, each found by a live run and now a scenario (docs/design/cf-ports.md
// 4a.4): with the fix reverted the scenario fails, with it the scenario passes. Each scenario states the outcome a
// person would see, not how the code gets there.
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { duplicateWorkflows, latestRegistered, missingWorkflows, parseRegistered, registerSince } from "../workflows/lib/livecheck.ts";
import * as policy from "../workflows/lib/policy.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { createRepoOps, type Exec } from "../workflows/lib/repo-ops.ts";
import { FakeGit } from "./fakes/git.ts";
import { runScenario, yoloConfig } from "./fakes/scenario.ts";

const noServerPath = createShell({ policy, serverPath: undefined });
const CONFLICT_REFUSAL = "Pull request is not mergeable: merge conflicts";
const state = (mergeable: string, status: string) => `{"mergeable":"${mergeable}","mergeStateStatus":"${status}","state":"OPEN"}`;

test("#81 merge conflict: a YOLO merge GitHub refuses for a conflict is rebased in a fix round and then merges, it does not stop at a person", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.refusals = [CONFLICT_REFUSAL];
      w.mergeStates = [state("CONFLICTING", "DIRTY")];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string }).outcome, "merged");
  assert.equal(r.world.mergeAttempts.length, 2);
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
    const ops = createRepoOps({ policy, git: new FakeGit(), shell: createShell({ policy, serverPath: `${bin}:/usr/bin:/bin` }) });
    const check = await ops.git.e2e(work, "t3-like-tool");
    assert.equal(check.ok, true, check.tail);
    assert.match(check.tail, /tool-found/);
    const without = createRepoOps({ policy, git: new FakeGit(), shell: noServerPath });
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
      w.refusals = [CONFLICT_REFUSAL];
      w.mergeStates = [state("UNKNOWN", "UNKNOWN")];
    },
  });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.world.merged().length, 1);
  assert.equal(r.world.mergeAttempts.length, 2);
  assert.deepEqual(r.engine.asked, []);
});

test("#82 UNKNOWN mergeability: an UNKNOWN read with a refusal that is not about conflicts goes to a person", async () => {
  const r = await runScenario({
    config: yoloConfig,
    setup: (w) => {
      w.refusals = ["Base branch policy prohibits the merge"];
      w.mergeStates = [state("UNKNOWN", "UNKNOWN")];
    },
  });
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.equal(r.world.merged().length, 0);
});

test("#82 UNKNOWN mergeability: the PR state is read again until GitHub knows whether it merges", async () => {
  const reads = [state("UNKNOWN", "UNKNOWN"), state("UNKNOWN", "UNKNOWN"), state("CONFLICTING", "DIRTY")];
  const calls: string[] = [];
  const exec: Exec = async (cmd) => {
    calls.push(cmd);
    return { code: 0, out: cmd === "gh" ? `${reads[calls.filter((c) => c === "gh").length - 1]}\n` : "" };
  };
  const ops = createRepoOps({ policy, git: new FakeGit(), shell: noServerPath, exec });
  const last = await ops.github.mergeState("/repo", "https://github.com/acme/app/pull/7");
  assert.equal(last, state("CONFLICTING", "DIRTY"));
  assert.equal(calls.filter((c) => c === "gh").length, 3);
  assert.equal(calls.filter((c) => c === "sleep").length, 2);

  calls.length = 0;
  const stuck = await createRepoOps({
    policy, git: new FakeGit(), shell: noServerPath, exec: async (cmd) => { calls.push(cmd); return { code: 0, out: cmd === "gh" ? state("UNKNOWN", "UNKNOWN") : "" }; },
  }).github.mergeState("/repo", "https://github.com/acme/app/pull/7");
  assert.equal(stuck, state("UNKNOWN", "UNKNOWN"), "after six reads the last one is returned");
  assert.equal(calls.filter((c) => c === "gh").length, 6);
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
const EXPECTED = ["cf-debt@1", "cf-watch@1", "cf@4", "cf@5"];
const logOfOldDeploy = registration("2026-11-26T10:00:00Z", EXPECTED);
const deployedAt = Date.parse("2026-11-26T12:00:00Z");

// What live-check.sh does after a deploy: from when does a registration event count, and is every workflow in it.
const check = (log: string, beforeHash: string, afterHash: string): { isWaiting: boolean; missing: ReadonlyArray<string> } => {
  const event = latestRegistered(parseRegistered(log), registerSince(beforeHash, afterHash, deployedAt));
  return event === null ? { isWaiting: true, missing: EXPECTED } : { isWaiting: false, missing: missingWorkflows(EXPECTED, event.workflows) };
};

test("#88 live-check: a deploy that leaves the workflow files byte-identical gets no new registration event, the latest one stands", () => {
  assert.deepEqual(check(logOfOldDeploy, "same-hash", "same-hash"), { isWaiting: false, missing: [] });
  assert.deepEqual(duplicateWorkflows(EXPECTED), []);
});

test("#88 live-check: a deploy that changes the files waits for the event that follows it, and ignores older ones", () => {
  assert.equal(check(logOfOldDeploy, "hash-before", "hash-after").isWaiting, true);
  const afterReload = `${logOfOldDeploy}\n${registration("2026-11-26T12:00:05Z", ["cf@4", "cf@5", "cf-debt@1"])}`;
  assert.deepEqual(check(afterReload, "hash-before", "hash-after"), { isWaiting: false, missing: ["cf-watch@1"] });
  const complete = `${afterReload}\n${registration("2026-11-26T12:00:09Z", EXPECTED)}`;
  assert.deepEqual(check(complete, "hash-before", "hash-after"), { isWaiting: false, missing: [] });
});
