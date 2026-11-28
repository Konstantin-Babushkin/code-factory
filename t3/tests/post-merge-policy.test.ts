// The pure decisions of the cf@7 post-merge live check (L61 task 4): what ended the check, and what that means for the base.
// Only `broken` shows the base is wrong (a revert PR); `cannot-judge` is never a pass and never a revert.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import {
  baselineChecks, isPostBaseRetryable, postDirName, postMergeHoldReason, postMergeStopMessage, postMergeVerdict, revertNoteText, runDirRemoval,
  type LiveReport, type PostBaseOutcome, type PostMergeEnd,
} from "../workflows/lib/policy.ts";

const good: LiveReport = {
  isLive: { met: true, evidence: "GET /thing shows the field" },
  criteria: [{ criterion: "the thing works", isUserVisible: true, met: true, evidence: "200" }],
  baseline: [{ check: "login works", met: true, evidence: "logged in" }],
};
const report = (over: Partial<LiveReport> = {}, criteria = 1, baseline = 1): PostMergeEnd => ({ stage: "report", report: { ...good, ...over }, criteria, baseline });

describe("which merged-base outcome is worth another try", () => {
  const table: ReadonlyArray<readonly [PostBaseOutcome, boolean]> = [
    ["ready", false], ["no-live-root", false], ["not-on-base", true], ["worktree-failed", false],
  ];
  for (const [outcome, isRetryable] of table) {
    test(`${outcome} is ${isRetryable ? "retried" : "final"}`, () => assert.equal(isPostBaseRetryable(outcome), isRetryable));
  }
});

describe("what a post-merge check that ended early means", () => {
  const table: ReadonlyArray<readonly [string, PostMergeEnd, "broken" | "cannot-judge", RegExp]> = [
    ["no CF_LIVE_ROOT", { stage: "base", outcome: "no-live-root", detail: "CF_LIVE_ROOT is not set" }, "cannot-judge", /\(no-live-root\): CF_LIVE_ROOT is not set/],
    ["a merge commit that is not on the base", { stage: "base", outcome: "not-on-base", detail: "merge commit abc is not an ancestor" }, "cannot-judge", /not-on-base.*not an ancestor/],
    ["a worktree that could not be made", { stage: "base", outcome: "worktree-failed", detail: "disk full" }, "cannot-judge", /worktree-failed.*disk full/],
    ["a failed post-merge command", { stage: "command", command: "scripts/live-check", tail: "a\nb\nc\nd\nboom" }, "broken", /\(scripts\/live-check\): c \| d \| boom$/],
    ["a setup Compose cannot read on the merged base", { stage: "plan", outcome: "failed", detail: "docker compose config exited 1" }, "broken", /setup cannot be read.*exited 1/],
    ["a service the merged base lacks", { stage: "plan", outcome: "invalid", detail: "service \"web\" is not in the Compose model" }, "broken", /setup cannot be read.*not in the Compose model/],
    ["no docker at the plan", { stage: "plan", outcome: "unavailable", detail: "the docker binary is missing" }, "cannot-judge", /cannot be used \(unavailable\): the docker binary is missing/],
    ["a refused plan", { stage: "plan", outcome: "refused", detail: "directory not visible" }, "cannot-judge", /\(refused\)/],
    ["a stack that failed to start", { stage: "start", outcome: "failed", detail: "docker compose up exited 1" }, "broken", /does not start on the merged base: docker compose up exited 1/],
    ["a stack that timed out", { stage: "start", outcome: "timedOut", detail: "no answer in 15 minutes" }, "broken", /does not start in time/],
    ["no docker at the start", { stage: "start", outcome: "unavailable", detail: "daemon gone" }, "cannot-judge", /\(unavailable\)/],
    ["a refused start", { stage: "start", outcome: "refused", detail: "not ours" }, "cannot-judge", /\(refused\)/],
    ["a network cf could not join", { stage: "start", outcome: "joinFailed", detail: "no network" }, "cannot-judge", /\(joinFailed\): no network/],
    ["an agent that errored or timed out", { stage: "agent", reason: "timed out after 1 hour" }, "cannot-judge", /agent did not report: timed out after 1 hour/],
  ];
  for (const [name, end, kind, text] of table) {
    test(`${name} is ${kind}, never a pass`, () => {
      const verdict = postMergeVerdict(end);
      assert.equal(verdict.kind, kind);
      assert.match("reason" in verdict ? verdict.reason : "", text);
    });
  }
});

describe("what the live-check agent's report means", () => {
  test("everything confirmed with evidence passes", () => assert.deepEqual(postMergeVerdict(report()), { kind: "pass" }));

  test("a change that is not live is broken", () => {
    const verdict = postMergeVerdict(report({ isLive: { met: false, evidence: "GET /thing 404" } }));
    assert.deepEqual(verdict, { kind: "broken", reason: "the change is not live on the merged base: GET /thing 404" });
  });

  test("a user-visible criterion that is not met is broken; one nobody can see is not judged by the running product", () => {
    const miss = { criterion: "the thing works", isUserVisible: true, met: false, evidence: "500" };
    assert.deepEqual(postMergeVerdict(report({ criteria: [miss] })), { kind: "broken", reason: "criterion not met: the thing works: 500" });
    assert.deepEqual(postMergeVerdict(report({ criteria: [{ ...miss, isUserVisible: false }] })), { kind: "pass" });
  });

  test("a baseline check that is not met is broken, and all that are not met are named", () => {
    const verdict = postMergeVerdict(report({
      baseline: [{ check: "login works", met: false, evidence: "401" }, { check: "list page", met: true, evidence: "ok" }, { check: "export", met: false, evidence: "500" }],
    }, 1, 3));
    assert.deepEqual(verdict, { kind: "broken", reason: "baseline check not met: login works: 401; baseline check not met: export: 500" });
  });

  test("a long list of problems is cut", () => {
    const many = Array.from({ length: 40 }, (_, i) => ({ check: `check ${i}`, met: false, evidence: "no" }));
    const verdict = postMergeVerdict(report({ baseline: many }, 1, 40));
    assert.equal(verdict.kind, "broken");
    assert.ok("reason" in verdict && verdict.reason.length <= 500);
  });

  test("an unmet item wins over a report that is also incomplete", () => {
    const verdict = postMergeVerdict(report({ isLive: { met: false, evidence: "gone" }, criteria: [] }, 2, 1));
    assert.equal(verdict.kind, "broken");
  });

  const incomplete: ReadonlyArray<readonly [string, PostMergeEnd, RegExp]> = [
    ["a criterion the report leaves out", report({}, 2, 1), /1 of 2 acceptance criteria reported/],
    ["a baseline check the report leaves out", report({}, 1, 2), /1 of 2 baseline checks reported/],
    ["no baseline entry at all", report({ baseline: [] }, 1, 1), /0 of 1 baseline checks reported/],
    ["no evidence for the change being live", report({ isLive: { met: true, evidence: " " } }), /an item has no evidence/],
    ["no evidence for a criterion", report({ criteria: [{ criterion: "c", isUserVisible: true, met: true, evidence: "" }] }), /an item has no evidence/],
    ["no evidence for a baseline check", report({ baseline: [{ check: "b", met: true, evidence: "" }] }), /an item has no evidence/],
  ];
  for (const [name, end, text] of incomplete) {
    test(`${name} is cannot-judge: the report does not confirm everything`, () => {
      const verdict = postMergeVerdict(end);
      assert.equal(verdict.kind, "cannot-judge");
      assert.match("reason" in verdict ? verdict.reason : "", text);
    });
  }

  test("more entries than were asked for do no harm", () => {
    assert.deepEqual(postMergeVerdict(report({ baseline: [...good.baseline, { check: "extra", met: true, evidence: "fine" }] })), { kind: "pass" });
  });
});

describe("the baseline the agent must report on", () => {
  test("the developer's sentences, or one default check that the service under test answers and is healthy", () => {
    assert.deepEqual(baselineChecks({ service: "web", baseline: ["login works", "export works"] }), ["login works", "export works"]);
    assert.deepEqual(baselineChecks({ service: "api", baseline: [] }), ["The service under test (api) answers requests and is healthy"]);
  });
});

describe("what the hold and the stop message say", () => {
  const pr = "https://github.com/acme/app/pull/7";
  test("a broken base names the PR and the reason; a base nobody could judge says so", () => {
    assert.equal(postMergeHoldReason({ kind: "broken", reason: "login 401" }, pr), `live check failed after merging ${pr}: login 401`);
    assert.equal(postMergeHoldReason({ kind: "cannot-judge", reason: "no root" }, pr), `live check could not judge the base after merging ${pr}: no root`);
  });

  test("the stop message of a broken base names the revert PR and the hold", () => {
    assert.equal(
      postMergeStopMessage({ kind: "broken", reason: "x" }, pr, "app", "revert PR https://github.com/acme/app/pull/8"),
      `live check failed: ${pr} merged, revert PR https://github.com/acme/app/pull/8, app on hold (cf unhold app)`,
    );
    assert.match(postMergeStopMessage({ kind: "broken", reason: "x" }, pr, "app", null), /merged, revert PR not opened, app on hold/);
  });

  test("the stop message of a base nobody could judge says that no revert PR was opened, and cuts a long reason", () => {
    const message = postMergeStopMessage({ kind: "cannot-judge", reason: "y".repeat(500) }, pr, "app", null);
    assert.ok(message.startsWith(`live check could not judge: ${pr} merged, no revert PR opened, app on hold (cf unhold app): yyy`));
    assert.ok(message.endsWith(`${"y".repeat(299)}…`), "the reason is cut to 300 characters");
  });

  test("the revert note says which way the revert went", () => {
    assert.equal(revertNoteText("https://x/8", false), "revert PR https://x/8");
    assert.equal(revertNoteText(null, true), "revert requested via GitHub; PR not found yet, check open PRs");
    assert.equal(revertNoteText(null, false), "revert PR not opened (open one by hand)");
  });
});

describe("the directory of the merged base", () => {
  test("one per run, safe characters, a direct child of CF_LIVE_ROOT the removal guard accepts", () => {
    const name = postDirName("run:thread:workflow%3Aabc:ordinal:1");
    assert.match(name, /^cf-post-[A-Za-z0-9]+$/);
    assert.notEqual(name, postDirName("run:thread:workflow%3Aabd:ordinal:1"));
    assert.equal(name, postDirName("run:thread:workflow%3Aabc:ordinal:1"));
    assert.deepEqual(runDirRemoval("/srv/cf-live", `/srv/cf-live/${name}`), { ok: true });
    assert.equal(runDirRemoval("/srv/cf-live", "/srv/cf-live/").ok, false);
    assert.equal(runDirRemoval("/srv/cf-live", "/srv/other/x").ok, false);
  });
});
