import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";

import {
  branchFor, bullets, changesRequestedSince, cut, fill, gateDecision,
  isLiveStatus, isReviewCapReached, releasesSlotAtAsk, isSameModel, isSha, isUsageLimit, joinSlotQueue, slotHolders, slugify, tail, taskId, withId, withoutId,
  checksVerdict, effectiveGateMode, holdRecord, holdTransition, isHeld, liveDirName, liveTail, runDirRemoval, LIVE_TAIL_LIMIT,
  mergeOutcomeOf, mergeVerdictText, prFailureText, failingChecksText, feedbackText, pickRevertPr, shellArgs, settleRun, describeRun, yoloSettings,
  leaseAfter, releasedLease, THREAD_LEASE_MS, watcherThreadLeaseKey, type Lease,
  runtimeProblemText, pauseRemainingMinutes, pauseWaitMinutes, PAUSE_RECHECK_MINUTES,
  classifyBaseRun, isTestFile, redCheckNote, redCheckVerdict, redDirName, testRunCommand,
  agentThreadIds, isThreadWorking, threadsToEnd, type JournalStep,
  hasWalkthrough, isVerifyProofFor, verifyProofVars, walkthroughHeadNote, walkthroughHeadOf, VERIFY_PROOF_TAIL_CHARS, prNumberOf, walkthroughDecision, walkthroughModel, walkthroughPageUrl, walkthroughSkipLine,
  WALKTHROUGH_MAX_ATTEMPTS, type WalkthroughFacts,
  asksAtStepFailure, stepClassOf, stepRetryOf, STEP_RETRY, type StepClass,
  groupOfStat, parseGroupId, pidfilePath, shouldKillGroup, type LeftoverFacts,
  type BaseOutcome, type BlockedAsk, type GateMode, type Hold, type RedCheckFile, type SpecKind,
} from "../workflows/lib/policy.ts";

test("slugify and branchFor", () => {
  const cases: ReadonlyArray<[string, string]> = [
    ["Table tests for X", "table-tests-for-x"],
    ["  --Weird__Title!!  ", "weird-title"],
    ["a".repeat(60), "a".repeat(40)],
  ];
  for (const [input, want] of cases) assert.equal(slugify(input), want);
  assert.equal(branchFor("T-0102", "Fix: the thing"), "cf/T-0102-fix-the-thing");
});

test("tail keeps the end", () => {
  assert.equal(tail("abc", 5), "abc");
  assert.equal(tail("abcdef", 3), "…def");
});

test("fill replaces known placeholders and leaves unknown ones", () => {
  assert.equal(fill("{{a}} and {{b}} and {{a}}", { a: "x" }), "x and {{b}} and x");
  assert.equal(fill("cost $5 {{a}}", { a: "$1" }), "cost $5 $1");
});

test("bullets", () => {
  assert.equal(bullets([]), "- (none)");
  assert.equal(bullets(["a", "b"]), "- a\n- b");
});

test("isSameModel", () => {
  const a = { instanceId: "claudeAgent", model: "claude-sonnet-5-5" };
  assert.equal(isSameModel(a, { ...a }), true);
  assert.equal(isSameModel(a, { ...a, model: "claude-opus-5-5" }), false);
  assert.equal(isSameModel(a, { ...a, instanceId: "codex" }), false);
});

test("isUsageLimit", () => {
  const cases: ReadonlyArray<[string, boolean]> = [
    ["Claude usage limit reached, resets at 3pm", true],
    ["HTTP 429 Too Many Requests", true],
    ["rate-limit exceeded", true],
    ["API overloaded", true],
    ["monthly quota exhausted", true],
    ["tests failed: 4290 passed", false],
    ["the agent gave up", false],
  ];
  for (const [reason, want] of cases) assert.equal(isUsageLimit(reason), want, reason);
});

test("gateDecision", () => {
  const cases: ReadonlyArray<[GateMode, number, ReadonlyArray<string>, "pass" | "ask"]> = [
    ["none", 0.9, ["q"], "pass"],
    ["human", 0, [], "ask"],
    ["auto", 0.2, [], "pass"],
    ["auto", 0.21, [], "ask"],
    ["auto", 0, ["which file?"], "ask"],
  ];
  for (const [mode, ambiguity, questions, want] of cases) {
    assert.equal(gateDecision(mode, ambiguity, questions, 0.2), want, `${mode} ${ambiguity} ${questions.length}`);
  }
});

test("joinSlotQueue: joins once at the tail, drops ended runs and duplicates", () => {
  const live = new Set(["a", "b", "me"]);
  const cases: ReadonlyArray<[ReadonlyArray<string>, ReadonlyArray<string>]> = [
    [[], ["me"]],
    [["a", "b"], ["a", "b", "me"]],
    [["gone", "a"], ["a", "me"]],
    [["a", "me", "b"], ["a", "me", "b"]],
    [["b", "me", "b", "me"], ["b", "me"]],
  ];
  for (const [queue, want] of cases) assert.deepEqual(joinSlotQueue(queue, live, "me"), want, queue.join());
});

test("slotHolders: only the head takes a slot, with room; dead heads are skipped; the review cap holds a start waiter but not the runs behind it", () => {
  const live = new Set(["a", "b", "c", "me"]);
  type Row = {
    readonly name: string; readonly running: ReadonlyArray<string>; readonly queue: ReadonlyArray<string>; readonly max: number;
    readonly starters?: ReadonlyArray<string>; readonly reviewing?: ReadonlyArray<string>; readonly cap?: number; readonly want: ReadonlyArray<string>;
  };
  const rows: ReadonlyArray<Row> = [
    { name: "the head with room is granted", running: [], queue: ["me"], max: 1, want: ["me"] },
    { name: "the head with no room waits", running: ["a"], queue: ["me", "b"], max: 1, want: ["a"] },
    { name: "room but not the head: waits", running: [], queue: ["a", "me"], max: 2, want: [] },
    { name: "the head with room next to a holder", running: ["a"], queue: ["me", "b"], max: 2, want: ["a", "me"] },
    { name: "a dead head is skipped", running: [], queue: ["gone", "me", "b"], max: 1, want: ["me"] },
    { name: "a dead holder drops out", running: ["gone", "a"], queue: ["b", "me"], max: 2, want: ["a"] },
    { name: "already holding: stays granted, once", running: ["me"], queue: ["a"], max: 1, want: ["me"] },
    { name: "not in the queue at all: nothing", running: [], queue: ["a"], max: 1, want: [] },
    { name: "capped start waiter at the head is not granted", running: [], queue: ["me", "b"], max: 1, starters: ["me", "b"], reviewing: ["a"], cap: 1, want: [] },
    { name: "the run behind a capped head passes it", running: [], queue: ["a", "me"], max: 1, starters: ["a"], reviewing: ["b"], cap: 1, want: ["me"] },
    { name: "a start waiter is not held while the cap has room", running: [], queue: ["a", "me"], max: 1, starters: ["a"], reviewing: ["b"], cap: 2, want: [] },
    { name: "a full cap holds only start waiters: the head that is no starter keeps its place", running: [], queue: ["a", "me"], max: 1, starters: ["me"], reviewing: ["b"], cap: 1, want: [] },
    { name: "the capped head keeps its place once the cap frees", running: [], queue: ["a", "me"], max: 1, starters: ["a", "me"], reviewing: [], cap: 1, want: [] },
    { name: "the asker is itself reviewing (a fix round) and counts toward the cap that holds the start waiter before it: it passes", running: [], queue: ["a", "me"], max: 1, starters: ["a"], reviewing: ["me"], cap: 1, want: ["me"] },
    { name: "the same state seen by the start waiter: it is held, not granted", running: [], queue: ["me", "a"], max: 1, starters: ["me"], reviewing: ["a"], cap: 1, want: [] },
    { name: "cap 2, the fix round tips the count: the start waiter ahead is held, the fix round passes", running: [], queue: ["a", "me"], max: 1, starters: ["a"], reviewing: ["b", "me"], cap: 2, want: ["me"] },
  ];
  for (const r of rows) {
    const got = slotHolders(r.running, { queue: r.queue, starters: r.starters ?? [], live, runId: "me", maxRunning: r.max, reviewing: r.reviewing ?? [], wipReviewCap: r.cap ?? 99 });
    assert.deepEqual(got, r.want, r.name);
  }
});

test("slotHolders: three waiters take the slot in request order whichever of them asks first after a release", () => {
  const live = new Set(["a", "b", "c"]);
  let queue: ReadonlyArray<string> = [];
  for (const id of ["a", "b", "c"]) queue = joinSlotQueue(queue, live, id);
  let running: ReadonlyArray<string> = [];
  const ask = (id: string): boolean => {
    running = slotHolders(running, { queue, starters: [], live, runId: id, maxRunning: 1, reviewing: [], wipReviewCap: 99 });
    return running.includes(id);
  };
  assert.deepEqual([ask("c"), ask("b"), ask("a")], [false, false, true]);
  queue = queue.filter((x) => x !== "a");
  running = [];
  assert.deepEqual([ask("c"), ask("b")], [false, true]);
  queue = queue.filter((x) => x !== "b");
  running = [];
  assert.equal(ask("c"), true);
});

test("releasesSlotAtAsk: only cf@9 and later, only when the repo does not hold the slot, for each of the three asks; from cf@11 only if the run holds one", () => {
  const asks: ReadonlyArray<BlockedAsk> = ["spec", "plan", "failure"];
  // version, holdSlotWhenBlocked, isSlotHeld, frees
  const cases: ReadonlyArray<[number, boolean, boolean, boolean]> = [
    [8, false, true, false],
    [8, true, true, false],
    [9, false, true, true],
    [9, false, false, true],
    [9, true, true, false],
    [10, false, true, true],
    [10, false, false, true],
    [11, false, true, true],
    [11, false, false, false],
    [11, true, true, false],
    [11, true, false, false],
    [12, false, true, true],
  ];
  for (const [version, holdSlotWhenBlocked, isSlotHeld, want] of cases) {
    for (const ask of asks) {
      assert.equal(releasesSlotAtAsk({ version, holdSlotWhenBlocked, ask, isSlotHeld }), want, `cf@${version} hold ${holdSlotWhenBlocked} held ${isSlotHeld} ${ask}`);
    }
  }
});

test("asksAtStepFailure: cf@11 and later only", () => {
  for (const [version, want] of [[8, false], [9, false], [10, false], [11, true], [12, true]] as const) assert.equal(asksAtStepFailure(version), want, `cf@${version}`);
});

test("stepClassOf: idempotent, once and plain steps by name, `#<n>` of a later try ignored; an unknown name is null", () => {
  const cases: ReadonlyArray<[string, StepClass | null]> = [
    ["id", "plain"], ["pushed-at-0", "plain"], ["discuss/pause-check-1", "plain"], ["discuss/limit", "plain"], ["slot-start-1", "plain"],
    ["slot-release-0", "plain"], ["slot-failed-rebase-1-1-1-1", "plain"], ["hold-check-1", "plain"], ["rt-lock-1-1-1", "plain"], ["pm-hold", "plain"],
    ["yolo-hold", "plain"], ["walkthrough-check-1", "plain"], ["walkthrough-render-1-1", "plain"], ["walkthrough-skip-2", "plain"],
    ["yolo-ready", "once"], ["ready-3", "once"], ["merge-3", "once"], ["close-1", "once"], ["rt-start-1-1", "once"], ["rt-start-1-2#2", "once"],
    ["pm-start", "once"], ["pm-command", "once"], ["yolo-live", "once"],
    ["discuss/budget?", "idempotent"], ["accept-1-1#2/budget?", "idempotent"], ["prompts", "idempotent"], ["rt-orphans", "idempotent"],
    ["publish-pr", "idempotent"], ["pm-base", "idempotent"], ["pm-plan", "idempotent"], ["pm-stop", "idempotent"], ["pm-drop", "idempotent"],
    ["rebase-1-1-1", "idempotent"], ["rebase-1-1-1#2", "idempotent"], ["verify-1-1-1", "idempotent"], ["e2e-1-1-1", "idempotent"],
    ["red-check-1-1-1", "idempotent"], ["rt-plan-1-1", "idempotent"], ["rt-stop-1-1", "idempotent"], ["yolo-checks-read-1", "idempotent"],
    ["yolo-merge-push-1", "idempotent"], ["yolo-push-1", "idempotent"], ["push-2", "idempotent"], ["feedback-2", "idempotent"],
    ["pr-poll-4", "idempotent"], ["yolo-revert-find", "idempotent"], ["pm-revert-find", "idempotent"],
    ["yolo-merge-1", "plain"], ["yolo-revert", "plain"], ["pm-revert", "plain"], ["yolo-merge-state-1", null], ["something-new", null],
  ];
  for (const [name, want] of cases) assert.equal(stepClassOf(name), want, name);
});

test("stepRetryOf: only an idempotent step retries, a bounded number of times", () => {
  assert.deepEqual(stepRetryOf("idempotent"), STEP_RETRY);
  assert.equal(stepRetryOf("once"), null);
  assert.equal(stepRetryOf("plain"), null);
  assert.ok(Number.isInteger(STEP_RETRY.times) && STEP_RETRY.times >= 1 && STEP_RETRY.times <= 5, "bounded");
  assert.ok(STEP_RETRY.seconds * (2 ** STEP_RETRY.times - 1) <= 15 * 60, "the retries together take at most 15 minutes");
});

test("isReviewCapReached counts only other live runs", () => {
  const live = new Set(["a", "b", "me"]);
  assert.equal(isReviewCapReached(["a", "b"], live, "me", 2), true);
  assert.equal(isReviewCapReached(["a", "gone"], live, "me", 2), false);
  assert.equal(isReviewCapReached(["a", "me"], live, "me", 2), false);
});

test("withId / withoutId", () => {
  assert.deepEqual(withId(["a", "me"], "me"), ["a", "me"]);
  assert.deepEqual(withId(["a"], "me"), ["a", "me"]);
  assert.deepEqual(withoutId(["a", "me"], "me"), ["a"]);
});

test("taskId", () => {
  assert.equal(taskId(102), "T-0102");
  assert.equal(taskId(12345), "T-12345");
});

test("changesRequestedSince picks the newest one after the last push", () => {
  const reviews = [
    { state: "changes-requested", submittedAt: "2026-11-26T10:00:00Z", body: "old", author: "" },
    { state: "approved", submittedAt: "2026-11-26T12:00:00Z", body: "ok", author: "kb" },
    { state: "changes-requested", submittedAt: "2026-11-26T13:00:00Z", body: "", author: "kb" },
  ];
  assert.equal(changesRequestedSince(reviews, "2026-11-26T11:00:00Z"), "kb: (no summary; see inline comments)");
  assert.equal(changesRequestedSince(reviews, "2026-11-26T14:00:00Z"), null);
  assert.equal(changesRequestedSince(reviews.slice(0, 1), "2026-11-26T09:00:00Z"), "reviewer: old");
});

test("isLiveStatus, isSha", () => {
  for (const [s, want] of [["running", true], ["waiting", true], ["paused", true], ["completed", false], ["stopped", false], [undefined, false]] as const) {
    assert.equal(isLiveStatus(s), want, String(s));
  }
  assert.equal(isSha("a".repeat(40)), true);
  assert.equal(isSha("$Format:%H$"), false);
  assert.equal(isSha(null), false);
});

test("effectiveGateMode: YOLO turns human into auto, never touches none", () => {
  const cases: ReadonlyArray<[GateMode, boolean, GateMode]> = [
    ["human", false, "human"], ["human", true, "auto"], ["auto", false, "auto"], ["auto", true, "auto"],
    ["none", false, "none"], ["none", true, "none"],
  ];
  for (const [mode, yolo, want] of cases) assert.equal(effectiveGateMode(mode, yolo), want, `${mode} ${yolo}`);
  // the auto gate still asks on open questions or high ambiguity, so YOLO never guesses an answer
  assert.equal(gateDecision(effectiveGateMode("human", true), 0.1, ["which db?"], 0.2), "ask");
  assert.equal(gateDecision(effectiveGateMode("human", true), 0.5, [], 0.2), "ask");
  assert.equal(gateDecision(effectiveGateMode("human", true), 0.1, [], 0.2), "pass");
});

test("yoloSettings: missing or mistyped fields take the defaults", () => {
  const off = { isYolo: false, postMerge: { command: null, timeoutMinutes: 30 } };
  assert.deepEqual(yoloSettings({}), off);
  assert.deepEqual(yoloSettings(undefined), off);
  assert.deepEqual(yoloSettings({ yolo: false }), off);
  assert.deepEqual(yoloSettings({ yolo: "true", postMerge: "ls" }), off);
  assert.deepEqual(yoloSettings({ yolo: true }), { isYolo: true, postMerge: { command: null, timeoutMinutes: 30 } });
  assert.deepEqual(yoloSettings({ yolo: true, postMerge: { command: "t3/bin/live-check.sh", timeoutMinutes: 12 } }),
    { isYolo: true, postMerge: { command: "t3/bin/live-check.sh", timeoutMinutes: 12 } });
  assert.deepEqual(yoloSettings({ postMerge: { command: "x" } }).postMerge, { command: "x", timeoutMinutes: 30 });
  assert.deepEqual(yoloSettings({ postMerge: { command: "", timeoutMinutes: 0 } }).postMerge, { command: null, timeoutMinutes: 30 });
  assert.deepEqual(yoloSettings({ postMerge: { command: null, timeoutMinutes: -5 } }).postMerge, { command: null, timeoutMinutes: 30 });
});

test("checksVerdict: state first, then checks; a timeout asks a person", () => {
  const kinds = (state: string, checks: string) => checksVerdict({ state, checks }).kind;
  for (const checks of ["passing", "none"]) assert.equal(kinds("open", checks), "merge", checks);
  assert.equal(kinds("open", "failing"), "fix");
  assert.equal(kinds("open", "pending"), "ask");
  assert.equal(kinds("open", "something-new"), "ask");
  for (const checks of ["passing", "none", "failing", "pending"]) {
    assert.equal(kinds("merged", checks), "merged", `merged ${checks}`);
    assert.equal(kinds("closed", checks), "closed", `closed ${checks}`);
  }
  assert.equal(kinds("OPEN", "passing"), "merge");
  assert.deepEqual(checksVerdict({ state: "closed", checks: "passing" }), { kind: "closed", reason: "PR closed on GitHub" });
  assert.equal(checksVerdict({ state: "", checks: "passing" }).kind, "closed");
  assert.deepEqual(checksVerdict(null), { kind: "ask" });
});

const HOLD: Hold = { since: "2026-11-26T10:00:00.000Z", reason: "live test failed", pr: "https://x/pull/7", revertPr: "https://x/pull/8", runId: "r1" };

test("isHeld", () => {
  assert.equal(isHeld(null), false);
  assert.equal(isHeld(HOLD), true);
  assert.equal(isHeld({ ...HOLD, pr: null, revertPr: null, runId: null }), true);
});

test("holdTransition: on once per hold, off once, a replaced hold is on again", () => {
  assert.equal(holdRecord(null), "off");
  assert.equal(holdRecord(HOLD), `on:${HOLD.since}`);
  assert.equal(holdTransition(null, null), "none");
  assert.equal(holdTransition("off", null), "none");
  assert.equal(holdTransition(null, HOLD), "on");
  assert.equal(holdTransition("off", HOLD), "on");
  assert.equal(holdTransition(holdRecord(HOLD), HOLD), "none");
  assert.equal(holdTransition(holdRecord(HOLD), null), "off");
  assert.equal(holdTransition("on:2026-11-25T00:00:00.000Z", HOLD), "on");
});

test("liveDirName: one per run, safe characters", () => {
  const a = liveDirName("run:thread:workflow%3Aabc:ordinal:1");
  assert.match(a, /^cf-live-[A-Za-z0-9]+$/);
  assert.notEqual(a, liveDirName("run:thread:workflow%3Aabd:ordinal:1"));
  assert.equal(a, liveDirName("run:thread:workflow%3Aabc:ordinal:1"));
});

test("liveTail keeps the end and never exceeds 4000 characters", () => {
  assert.equal(liveTail("short"), "short");
  assert.equal(liveTail(""), "");
  const exact = "x".repeat(LIVE_TAIL_LIMIT);
  assert.equal(liveTail(exact), exact);
  const long = `${"a".repeat(5000)}END`;
  const cutOff = liveTail(long);
  assert.equal(cutOff.length, LIVE_TAIL_LIMIT);
  assert.ok(cutOff.startsWith("…") && cutOff.endsWith("END"));
  assert.equal(liveTail("y".repeat(LIVE_TAIL_LIMIT + 1)).length, LIVE_TAIL_LIMIT);
});

test("pickRevertPr: by the Reverts line in the body, else by title", () => {
  const list = [
    { url: "https://x/pull/9", title: 'Revert "Other"', body: "Reverts org/repo#70" },
    { url: "https://x/pull/10", title: 'Revert "T-0108: yolo"', body: "Reverts org/repo#7" },
  ];
  assert.equal(pickRevertPr(list, "7", "T-0108: yolo"), "https://x/pull/10");
  assert.equal(pickRevertPr(list, "70", "x"), "https://x/pull/9");
  assert.equal(pickRevertPr([{ url: "https://x/pull/11", title: 'Revert "T-0108: yolo"', body: "" }], "7", "T-0108: yolo"), "https://x/pull/11");
  assert.equal(pickRevertPr([{ url: "", title: 'Revert "T-0108: yolo"', body: "Reverts org/repo#7" }], "7", "T-0108: yolo"), null);
  assert.equal(pickRevertPr([{ url: "https://x/pull/12", title: 'Fix "T-0108: yolo"', body: "" }], "7", "T-0108: yolo"), null);
  assert.equal(pickRevertPr(list, "71", "nothing"), null);
  assert.equal(pickRevertPr([], "7", "t"), null);
  assert.equal(pickRevertPr(list, "7|.*", "t"), null);
});

test("shellArgs puts the server PATH back in front of a login shell's PATH", () => {
  assert.deepEqual(shellArgs("make verify", undefined), ["-lc", "make verify"]);
  assert.deepEqual(shellArgs("make verify", ""), ["-lc", "make verify"]);
  const args = shellArgs("echo hi", "/a b:/c");
  assert.equal(args[0], "-lc");
  assert.ok(args[1]!.endsWith("; echo hi"));
  assert.ok(args[1]!.startsWith(`PATH='/a b:/c':"$PATH"`));
  // a quote in the PATH cannot end the quoting
  const out = execFileSync("sh", shellArgs('printf %s "$PATH"', "/it's:/x"), { encoding: "utf8", env: { PATH: "/usr/bin:/bin" } });
  assert.ok(out.startsWith("/it's:/x:"), out);
  // the server PATH wins over what the shell had, and the shell's own entries stay
  const out2 = execFileSync("sh", ["-c", shellArgs("printf %s \"$PATH\"", "/srv/bin")[1]!], { encoding: "utf8", env: { PATH: "/usr/bin:/bin" } });
  assert.equal(out2, "/srv/bin:/usr/bin:/bin");
});

test("settleRun: exit 0 is ok, another exit is failed with its code, a signal is failed 1, a timeout wins over any exit", () => {
  const cut = (s: string) => s.toUpperCase();
  const cases: ReadonlyArray<[Parameters<typeof settleRun>[0], ReturnType<typeof settleRun>, string]> = [
    [{ exitCode: 0, isTimedOut: false, output: "a" }, { ok: true, tail: "A" }, "success"],
    [{ exitCode: 3, isTimedOut: false, output: "b" }, { failed: true, exitCode: 3, tail: "B" }, "failure keeps the exit code"],
    [{ exitCode: null, isTimedOut: false, output: "c" }, { failed: true, exitCode: 1, tail: "C" }, "killed by a signal"],
    [{ exitCode: null, isTimedOut: true, output: "d" }, { timedOut: true, tail: "D" }, "timeout"],
    [{ exitCode: 0, isTimedOut: true, output: "e" }, { timedOut: true, tail: "E" }, "a timeout is not a pass even if the exit was 0"],
  ];
  for (const [raw, want, why] of cases) assert.deepEqual(settleRun(raw, cut), want, why);
});

test("describeRun words the three results the way the step reasons always read", () => {
  assert.deepEqual(describeRun("verify", { ok: true, tail: "t" }), { ok: true, reason: "verify passed", tail: "t" });
  assert.deepEqual(describeRun("e2e", { failed: true, exitCode: 2, tail: "t" }), { ok: false, reason: "e2e exit 2", tail: "t" });
  assert.deepEqual(describeRun("verify", { timedOut: true, tail: "t" }), { ok: false, reason: "verify timed out", tail: "t" });
});

test("pauseRemainingMinutes: whole minutes left, rounded up, 0 with no entry or an expired one", () => {
  const now = Date.parse("2026-11-26T10:00:00.000Z");
  const at = (ms: number) => ({ until: new Date(now + ms).toISOString(), reason: "x" });
  const cases: ReadonlyArray<[string, ReturnType<typeof at> | null, number]> = [
    ["no entry", null, 0],
    ["expired", at(-60000), 0],
    ["ends now", at(0), 0],
    ["one second left", at(1000), 1],
    ["exactly 5 min", at(5 * 60000), 5],
    ["5 min and 1 s", at(5 * 60000 + 1000), 6],
    ["45 min", at(45 * 60000), 45],
  ];
  for (const [name, pause, want] of cases) assert.equal(pauseRemainingMinutes(pause, now), want, name);
});

test("pauseWaitMinutes: the whole pause when shorter than the re-check, else the re-check", () => {
  assert.equal(PAUSE_RECHECK_MINUTES, 10);
  const cases: ReadonlyArray<[number, number]> = [[1, 1], [3, 3], [10, 10], [11, 10], [45, 10]];
  for (const [left, want] of cases) assert.equal(pauseWaitMinutes(left), want, `${left} min left`);
});

test("cut", () => {
  assert.equal(cut("abcdef", 4), "abc…");
  assert.equal(cut("abc", 4), "abc");
});

// ---------- red-first check ----------

const file = (outcome: BaseOutcome, isNew = true, path = "t3/tests/a.test.ts"): RedCheckFile => ({ path, isNew, outcome });

test("redCheckVerdict: a fix needs a test file that fails on the base", () => {
  const cases: ReadonlyArray<[string, SpecKind | undefined, ReadonlyArray<RedCheckFile>, "pass" | "send-back"]> = [
    ["fix, a new test fails on base", "fix", [file("fails")], "pass"],
    ["fix, a changed test fails on base", "fix", [file("fails", false)], "pass"],
    ["fix, one of several fails on base", "fix", [file("passes"), file("fails", true, "b.test.ts")], "pass"],
    ["fix, every test passes on base", "fix", [file("passes"), file("passes", false, "b.test.ts")], "send-back"],
    ["fix, no test file changed", "fix", [], "send-back"],
    ["fix, a new test errors on base (it imports what the base lacks)", "fix", [file("errors")], "pass"],
    ["fix, a changed test errors on base", "fix", [file("errors", false)], "send-back"],
    ["fix, only unrunnable tests", "fix", [file("unrunnable"), file("unrunnable", false, "b.spec.tsx")], "send-back"],
    ["fix, a new test cannot load an npm package on base", "fix", [file("missing-dependency")], "send-back"],
    ["fix, a changed test cannot load an npm package on base", "fix", [file("missing-dependency", false)], "send-back"],
    ["fix, one test misses a package, another fails on base", "fix", [file("missing-dependency"), file("fails", true, "b.test.ts")], "pass"],
    ["change, nothing changed", "change", [], "pass"],
    ["change, every test passes on base", "change", [file("passes")], "pass"],
    ["no kind (an older spec) is a change", undefined, [file("passes")], "pass"],
  ];
  for (const [name, kind, results, want] of cases) assert.equal(redCheckVerdict(kind, results), want, name);
});

test("isTestFile: test files of the repo's kinds, not their helpers", () => {
  for (const yes of ["t3/tests/policy.test.ts", "a/b.spec.mjs", "x.test.js", "tests/test_cfpkg_add.py", "pkg/mod_test.py", "test_x.py"]) {
    assert.equal(isTestFile(yes), true, yes);
  }
  for (const no of ["t3/tests/fakes/git.ts", "tests/cf_cmd.py", "t3/workflows/lib/policy.ts", "docs/test_notes.md", "t3/tests/transcript-lines.ts"]) {
    assert.equal(isTestFile(no), false, no);
  }
});

test("testRunCommand: the configured command wins, else the runner of the file's kind, else none", () => {
  assert.equal(testRunCommand("t3/tests/a.test.ts", null), "node --test 't3/tests/a.test.ts'");
  assert.equal(testRunCommand("tests/test_x.py", null), "uv run pytest 'tests/test_x.py'");
  assert.equal(testRunCommand("a/b.spec.ts", null), null);
  assert.equal(testRunCommand("a/b.spec.ts", "npx vitest run {{file}}"), "npx vitest run 'a/b.spec.ts'");
  assert.equal(testRunCommand("t3/tests/a.test.ts", "  "), "node --test 't3/tests/a.test.ts'");
  assert.equal(testRunCommand("it's.test.ts", null), `node --test 'it'\\''s.test.ts'`);
});

test("classifyBaseRun: a failed test is a failure, a file that does not load or a missing runner is an error", () => {
  assert.equal(classifyBaseRun({ ok: true, tail: "" }), "passes");
  assert.equal(classifyBaseRun({ timedOut: true, tail: "" }), "errors");
  assert.equal(classifyBaseRun({ failed: true, exitCode: 1, tail: "AssertionError: 1 !== 2" }), "fails");
  assert.equal(classifyBaseRun({ failed: true, exitCode: 127, tail: "" }), "errors");
  assert.equal(classifyBaseRun({ failed: true, exitCode: 126, tail: "" }), "errors");
  for (const tail of [
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/x/new.ts'",
    "SyntaxError: The requested module './p.ts' does not provide an export named 'f'",
    "ModuleNotFoundError: No module named 'cf.new'",
    "ERROR collecting tests/test_x.py",
    "sh: 1: uv: command not found",
  ]) assert.equal(classifyBaseRun({ failed: true, exitCode: 1, tail }), "errors", tail);
});

test("classifyBaseRun: a missing bare npm package is not red, a missing repo file still is an error", () => {
  const run = (tail: string) => classifyBaseRun({ failed: true, exitCode: 1, tail });
  for (const tail of [
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'fast-check' imported from /w/t3/tests/new.test.ts",
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find package '@eslint/js' imported from /w/t3/tests/new.test.ts",
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'eslint' imported from /w/t3/tests/new.test.ts",
  ]) assert.equal(run(tail), "missing-dependency", tail);
  for (const tail of [
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/w/t3/workflows/lib/new.ts' imported from /w/t3/tests/new.test.ts",
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find package './lib/new.ts' imported from /w/x.ts",
    "Error [ERR_MODULE_NOT_FOUND]: Cannot find package '/w/lib/new.ts' imported from /w/x.ts",
    "SyntaxError: The requested module './p.ts' does not provide an export named 'f'",
  ]) assert.equal(run(tail), "errors", tail);
  assert.equal(run("AssertionError: 1 !== 2"), "fails");
  assert.equal(classifyBaseRun({ failed: true, exitCode: 127, tail: "Cannot find package 'x'" }), "errors");
});

test("redCheckNote lists each file with its outcome, or says that none changed", () => {
  assert.equal(redCheckNote("main", []), "No test file was added or changed on the branch.");
  assert.equal(
    redCheckNote("main", [file("passes"), file("errors", false, "b.test.ts")]),
    "t3/tests/a.test.ts (new): passes on origin/main\nb.test.ts (changed): errors on origin/main",
  );
  assert.equal(
    redCheckNote("main", [file("missing-dependency")]),
    "t3/tests/a.test.ts (new): an npm package it imports is missing on the base, so this is not red on origin/main",
  );
});

test("redDirName: one directory per run, safe characters only", () => {
  assert.equal(redDirName("run:ab-12"), "cf-red-runab12");
  assert.equal(redDirName("x".repeat(40)), `cf-red-${"x".repeat(24)}`);
});

test("mergeOutcomeOf: the typed decision the GitHub port makes after a refused merge", () => {
  const view = (state: string, mergeability: string, mergeStatus: string) => ({ state, mergeability, mergeStatus });
  const cases: ReadonlyArray<[ReturnType<typeof view>, string, string, string]> = [
    [view("merged", "unknown", "unknown"), "", "merged", "merged elsewhere"],
    [view("open", "conflicting", "dirty"), "", "conflict", "conflicts with the base"],
    [view("open", "conflicting", "blocked"), "", "conflict", "conflicting alone decides"],
    [view("open", "mergeable", "dirty"), "", "conflict", "dirty alone decides"],
    [view("open", "mergeable", "behind"), "", "conflict", "base moved"],
    [view("open", "unknown", "unknown"), "Pull Request has merge conflicts", "conflict", "unknown while the refusal names conflicts"],
    [view("open", "unknown", "unknown"), "base branch policy prohibits the merge", "other", "unknown, other refusal"],
    [view("open", "mergeable", "blocked"), "merge conflicts", "other", "conflict text counts only while mergeability is unknown"],
    [view("open", "mergeable", "clean"), "", "other", "refused though clean"],
    [view("closed", "conflicting", "dirty"), "", "other", "closed PR"],
  ];
  for (const [v, refusal, want, why] of cases) assert.equal(mergeOutcomeOf(v, refusal), want, why);
});

test("the merge verdict is journaled as one word", () => {
  assert.equal(mergeVerdictText({ kind: "merged" }), "merged");
  assert.equal(mergeVerdictText({ kind: "conflict" }), "conflict");
  assert.equal(mergeVerdictText({ kind: "failed" }), "other");
  assert.equal(mergeVerdictText({ kind: "not-found" }), "other");
});

test("prFailureText says why, or that the PR is gone", () => {
  assert.equal(prFailureText({ kind: "failed", reason: "boom" }), "boom");
  assert.equal(prFailureText({ kind: "not-found" }), "pull request not found");
});

test("failingChecksText lists the checks that are failing or pending with their links, nothing else", () => {
  const checks = [
    { name: "build", state: "failing", link: "https://ci/1" },
    { name: "lint", state: "passing", link: "https://ci/2" },
    { name: "docs", state: "skipped", link: "https://ci/3" },
    { name: "e2e", state: "pending", link: "https://ci/4" },
  ];
  assert.equal(failingChecksText(checks), "- build (failing) https://ci/1\n- e2e (pending) https://ci/4");
  assert.equal(failingChecksText(checks.slice(1, 3)), "(no check is failing or pending now)");
  assert.equal(failingChecksText([]), "(no check is failing or pending now)");
});

test("feedbackText puts the conversation first and the inline comments, with file and line, after it", () => {
  const text = feedbackText([
    { author: "ann", body: "please split it", path: null, line: null },
    { author: "bob", body: "rename this", path: "a.ts", line: 12 },
    { author: "cy", body: "outdated", path: "b.ts", line: null },
  ]);
  assert.equal(text, "ann: please split it\n--- inline ---\na.ts:12 bob: rename this\nb.ts:? cy: outdated");
  assert.equal(feedbackText([]), "\n--- inline ---\n");
  const long = feedbackText([{ author: "x", body: "y".repeat(9000), path: null, line: null }, { author: "z", body: "last", path: "a.ts", line: 1 }]);
  assert.equal(long.length, 6001, "the end of the text, marked with an ellipsis");
  assert.ok(long.startsWith("…") && long.endsWith("a.ts:1 z: last"));
});

const REMOVAL_CASES: ReadonlyArray<[string, string, string, string | null]> = [
  ["a proper child", "/tmp", "/tmp/cf-live-run1", null],
  ["a proper child of a temp dir with a trailing slash", "/tmp/", "/tmp/cf-red-run1", null],
  ["a child of a deeper temp dir", "/var/tmp/cf-test-ab12", "/var/tmp/cf-test-ab12/cf-live-run1", null],
  ["the temp dir itself", "/tmp", "/tmp", "is not inside the temp dir"],
  ["the temp dir itself with a trailing slash on the dir", "/tmp", "/tmp/", "has no directory name"],
  ["the temp dir with a trailing slash, as the dir", "/tmp/", "/tmp/", "has no directory name"],
  ["an empty name", "/tmp", "/tmp/", "has no directory name"],
  ["the dot name", "/tmp", "/tmp/.", "has no directory name"],
  ["a path outside the temp dir", "/tmp", "/home/factory/cf-live-run1", "is not inside the temp dir"],
  ["a sibling that shares the prefix", "/tmp", "/tmpx/cf-live-run1", "is not inside the temp dir"],
  ["the parent of the temp dir", "/tmp/a", "/tmp", "is not inside the temp dir"],
  ["a nested path", "/tmp", "/tmp/a/b", "is not a direct child of the temp dir"],
  ["a child with a trailing slash", "/tmp", "/tmp/cf-live-run1/", "is not a direct child of the temp dir"],
  ["a double slash", "/tmp", "/tmp//cf-live-run1", "is not a direct child of the temp dir"],
  ["a path climbing out with ..", "/tmp", "/tmp/../etc", "has a `..` segment"],
  ["a path climbing out inside a child", "/tmp", "/tmp/a/..", "has a `..` segment"],
  ["the parent as the name", "/tmp", "/tmp/..", "has a `..` segment"],
  ["an empty temp dir", "", "/cf-live-run1", "is not under a named temp dir"],
  ["the root as the temp dir", "/", "/cf-live-run1", "is not under a named temp dir"],
];
for (const [name, tempDir, dir, why] of REMOVAL_CASES) {
  test(`runDirRemoval: ${name}`, () => {
    const verdict = runDirRemoval(tempDir, dir);
    if (why === null) return assert.deepEqual(verdict, { ok: true });
    assert.deepEqual(verdict, { ok: false, reason: `${dir} ${why} (temp dir ${tempDir})` });
  });
}

test("runtimeProblemText names what is missing for unavailable and passes the reason through for failed and refused", () => {
  const cases: ReadonlyArray<[string, Parameters<typeof runtimeProblemText>[0], string]> = [
    ["unavailable names the missing piece", { kind: "unavailable", missing: "docker" }, "docker is missing"],
    ["failed gives the reason as is", { kind: "failed", reason: "compose up exited 1" }, "compose up exited 1"],
    ["refused gives the reason as is", { kind: "refused", reason: "project is not owned by cf" }, "project is not owned by cf"],
  ];
  for (const [name, result, want] of cases) assert.equal(runtimeProblemText(result), want, name);
});

test("a lease goes to a holder when it is free, expired or its own, and stays with another holder until it runs out", () => {
  const at = "2026-11-29T10:00:00.000Z";
  const now = Date.parse(at);
  const other = (until: number): Lease => ({ holder: "b", until: new Date(until).toISOString() });
  const mine = { holder: "a", until: new Date(now + 5000).toISOString() };
  assert.deepEqual(leaseAfter(null, "a", now, 5000), mine);
  assert.deepEqual(leaseAfter(other(now - 1), "a", now, 5000), mine);
  assert.deepEqual(leaseAfter(other(now), "a", now, 5000), mine);
  assert.deepEqual(leaseAfter({ holder: "a", until: new Date(now + 5).toISOString() }, "a", now, 5000), mine);
  assert.deepEqual(leaseAfter(other(now + 1), "a", now, 5000), other(now + 1));
  assert.deepEqual(releasedLease("a", now), { holder: "a", until: at });
});

test("the thread lease is per shift and date, outside the key prefix that lists thread ids, and outlives the slowest thread start", () => {
  const key = watcherThreadLeaseKey({ name: "night", holder: "cron", date: "2026-11-29" });
  assert.equal(key, "cf/watcher/thread-lease/night/2026-11-29");
  assert.equal(key.startsWith("cf/watcher/thread/"), false);
  assert.ok(THREAD_LEASE_MS > 2 * 60_000, "the t3 CLI port's default timeout is 2 min");
});

test("firstSentence keeps the goal's first sentence, flattened and capped", async () => {
  const { firstSentence } = await import("../workflows/lib/policy.ts");
  const cases: ReadonlyArray<[string, string]> = [
    ["A replay no longer resets state. Items in terminal are kept.", "A replay no longer resets state."],
    ["Uses `a.b()` and\n  wraps lines. Rest.", "Uses `a.b()` and wraps lines."],
    ["No full stop here", "No full stop here"],
    ["x".repeat(300), `${"x".repeat(199)}…`],
  ];
  for (const [goal, want] of cases) assert.equal(firstSentence(goal), want);
});

test("prBody is short: goal line, summary, one checks line; lists only failed acceptance", async () => {
  const { prBody } = await import("../workflows/lib/policy.ts");
  const base = {
    id: "T-0900", version: 8, goal: "Fix the replay. Long detail follows.", summary: "Guarded the UPDATE.\n",
    verifyCommand: "make verify", commit: "0123456789abcdef", e2eCommand: null, reviewerModel: "opus", reviewVerdict: "approve", rounds: 1,
    accept: { results: [{ criterion: "a", met: true }, { criterion: "b", met: true }] }, runtime: null,
  };
  const plain = prBody(base);
  assert.ok(plain.startsWith("Fix the replay.\n\n## Summary\nGuarded the UPDATE.\n\nChecks: verify ✅ `make verify` at 0123456 · review approve (opus, 1 round) · acceptance 2/2\n"));
  assert.doesNotMatch(plain, /Long detail|## Spec|Acceptance not met/);
  assert.match(plain, /Task T-0900 \(`cf@8`\)/);
  const full = prBody({
    ...base, e2eCommand: "make e2e", rounds: 2, accept: { results: [{ criterion: "a", met: true }, { criterion: "b", met: false }] },
    runtime: { commit: "c", project: "cf-t-0900", services: ["web"], verdict: "passed" },
  });
  assert.match(full, /· e2e ✅ `make e2e` · review approve \(opus, 2 rounds\) · acceptance 1\/2 · local stack ✅ \(cf-t-0900\)/);
  assert.match(full, /Acceptance not met:\n- b\n/);
  assert.equal(prBody({ ...base, accept: null }).includes("acceptance"), false);
});

test("agentThreadIds lists the threads of the run's own agent steps, each once, in step order", () => {
  const cases: ReadonlyArray<[string, ReadonlyArray<JournalStep>, ReadonlyArray<string>]> = [
    ["no steps", [], []],
    ["an agent step with a thread", [{ kind: "agent", threadId: "t1" }], ["t1"]],
    ["an agent step that never got a thread", [{ kind: "agent", threadId: null }], []],
    ["a thread of a step that is not an agent step", [{ kind: "step", threadId: "t9" }, { kind: "ask", threadId: "t8" }], []],
    ["a thread used by two agent steps (a continued thread)", [{ kind: "agent", threadId: "t1" }, { kind: "agent", threadId: "t2" }, { kind: "agent", threadId: "t1" }], ["t1", "t2"]],
  ];
  for (const [name, steps, expected] of cases) assert.deepEqual(agentThreadIds(steps), expected, name);
});

test("threadsToEnd picks the threads in a turn, including one held open by a background task, and no idle or unknown one", () => {
  const cases: ReadonlyArray<[string, string | null, boolean]> = [
    ["running", "running", true],
    ["waiting on a background task", "waiting", true],
    ["starting", "starting", true],
    ["queued", "queued", true],
    ["preparing", "preparing", true],
    ["completed", "completed", false],
    ["failed", "failed", false],
    ["interrupted", "interrupted", false],
    ["a state T3 may add later", "archived", false],
    ["no state (the thread is gone or unreadable)", null, false],
  ];
  for (const [name, status, isEnded] of cases) {
    assert.equal(isThreadWorking(status), isEnded, name);
    assert.deepEqual(threadsToEnd([{ threadId: "t", status }]), isEnded ? ["t"] : [], name);
  }
  assert.deepEqual(threadsToEnd([{ threadId: "a", status: "completed" }, { threadId: "b", status: "waiting" }, { threadId: "c", status: "running" }]), ["b", "c"]);
});

test("hasWalkthrough: cf@10 and later only", () => {
  const cases: ReadonlyArray<[number, boolean]> = [[8, false], [9, false], [10, true], [11, true]];
  for (const [version, want] of cases) assert.equal(hasWalkthrough(version), want, `cf@${version}`);
  assert.equal(WALKTHROUGH_MAX_ATTEMPTS, 2);
});

test("walkthroughDecision: every PR a person reviews, but never into a repo that would commit the pages", () => {
  const facts = (over: Partial<WalkthroughFacts> = {}): WalkthroughFacts => ({ prNumber: 7, isIgnored: true, ...over });
  const skip = (reason: string) => ({ kind: "skip", reason });
  const cases: ReadonlyArray<[string, WalkthroughFacts, unknown]> = [
    ["ignored", facts(), { kind: "build", prNumber: 7 }],
    ["not ignored", facts({ isIgnored: false }), skip("the repo does not gitignore /.pr-walkthroughs/")],
    ["ignore unknown", facts({ isIgnored: null }), skip("git could not tell whether /.pr-walkthroughs/ is gitignored")],
    ["no PR number", facts({ prNumber: null }), skip("the PR url has no number")],
    ["no PR number beats the rest", facts({ prNumber: null, isIgnored: false }), skip("the PR url has no number")],
  ];
  for (const [name, f, want] of cases) assert.deepEqual(walkthroughDecision(f), want, name);
});

test("prNumberOf reads the number at the end of a pull request url", () => {
  const cases: ReadonlyArray<[string, number | null]> = [
    ["https://github.com/acme/app/pull/286", 286],
    ["https://github.com/acme/app/pull/286/files", 286],
    ["https://github.com/acme/app/pull/286?x=1", 286],
    ["https://github.com/acme/app/pull/", null],
    ["https://github.com/acme/app/issues/286", null],
    ["", null],
  ];
  for (const [url, want] of cases) assert.equal(prNumberOf(url), want, url);
});

test("walkthroughPageUrl: the host port when the container knows it, else the served path", () => {
  const cases: ReadonlyArray<[string, string | null, string]> = [
    ["/factory/repos/app", "7765", "http://localhost:7765/app/9.html"],
    ["/factory/repos/app/", "7777", "http://localhost:7777/app/9.html"],
    ["/factory/repos/app", null, "/app/9.html"],
    ["/factory/repos/app", "", "/app/9.html"],
    ["/factory/repos/app", "abc", "/app/9.html"],
    ["/factory/repos/app", "0", "/app/9.html"],
    ["/factory/repos/app", "70000", "/app/9.html"],
    ["/factory/repos/app", "77.5", "/app/9.html"],
    ["/factory/repos/app", "65535", "http://localhost:65535/app/9.html"],
    ["/factory/repos/app", "1", "http://localhost:1/app/9.html"],
  ];
  for (const [project, port, want] of cases) assert.equal(walkthroughPageUrl(project, 9, port), want, `${project} ${port}`);
});

test("walkthroughModel: the repo's walkthrough role, else the implementer", () => {
  const implementer = { instanceId: "a", model: "m1" };
  const own = { instanceId: "b", model: "m2" };
  assert.deepEqual(walkthroughModel({ implementer }), implementer);
  assert.deepEqual(walkthroughModel({ implementer, walkthrough: own }), own);
});

test("walkthroughSkipLine names the task, the PR and the reason on one line", () => {
  assert.equal(walkthroughSkipLine("T-0900", 12, "bad\n  data"), "walkthrough: T-0900 PR #12: skipped: bad data");
  assert.equal(walkthroughSkipLine("T-0900", null, "x"), "walkthrough: T-0900 PR #?: skipped: x");
  assert.equal(walkthroughSkipLine("T-0900", 1, "y".repeat(400)).length, "walkthrough: T-0900 PR #1: skipped: ".length + 300);
});

test("pidfilePath keeps the file out of git status and out of a worktree's own admin directory", () => {
  const cases: ReadonlyArray<[string, string, Parameters<typeof pidfilePath>[1], string]> = [
    ["plain repo", "/w/repo", { kind: "dir" }, "/w/repo/.git/cf-shell-pids/%2Fw%2Frepo.pid"],
    ["trailing slash", "/w/repo/", { kind: "dir" }, "/w/repo/.git/cf-shell-pids/%2Fw%2Frepo%2F.pid"],
    ["linked worktree: the main repo's git dir", "/w/wt", { kind: "file", text: "gitdir: /r/.git/worktrees/wt\n" }, "/r/.git/cf-shell-pids/%2Fw%2Fwt.pid"],
    ["relative gitdir", "/w/wt", { kind: "file", text: "gitdir: ../r/.git/worktrees/wt" }, "/w/wt/../r/.git/cf-shell-pids/%2Fw%2Fwt.pid"],
    ["gitdir with trailing slash", "/w/wt", { kind: "file", text: "gitdir: /r/gd/\n" }, "/r/gd/cf-shell-pids/%2Fw%2Fwt.pid"],
    ["gitdir after another line", "/w/wt", { kind: "file", text: "x\ngitdir: /r/gd\n" }, "/r/gd/cf-shell-pids/%2Fw%2Fwt.pid"],
    ["a worktree directory of a gitdir is not stripped elsewhere", "/w/wt", { kind: "file", text: "gitdir: /r/worktrees/x/gd" }, "/r/worktrees/x/gd/cf-shell-pids/%2Fw%2Fwt.pid"],
    ["a .git file naming nothing", "/w/wt", { kind: "file", text: "garbage" }, "/w/wt/.cf-shell.pid"],
    ["an empty gitdir", "/w/wt", { kind: "file", text: "gitdir:   \n" }, "/w/wt/.cf-shell.pid"],
    ["not a git work tree", "/w/plain", { kind: "none" }, "/w/plain/.cf-shell.pid"],
  ];
  for (const [name, cwd, dotGit, want] of cases) assert.equal(pidfilePath(cwd, dotGit), want, name);
  assert.notEqual(pidfilePath("/a/b", { kind: "dir" }), pidfilePath("/a_b", { kind: "dir" }));
  assert.notEqual(pidfilePath("/a/b", { kind: "dir" }), pidfilePath("/a%2Fb", { kind: "dir" }));
});

test("parseGroupId reads a positive integer and nothing else", () => {
  const cases: ReadonlyArray<[string, number | null]> = [
    ["1234", 1234], ["1234\n", 1234], ["  7  \n", 7], ["", null], ["\n", null], ["abc", null], ["12 34", null], ["1.5", null],
    ["0", null], ["-5", null], ["+5", null], ["007", null], ["1e3", null], ["99999999999999999999", null],
  ];
  for (const [text, want] of cases) assert.equal(parseGroupId(text), want, JSON.stringify(text));
});

test("groupOfStat reads the process group of a /proc stat line", () => {
  const cases: ReadonlyArray<[string, number | null]> = [
    ["42 (sleep) S 41 40 40 0 -1 4194304", 40],
    ["42 (a b) c) S 41 77 40 0", 77],
    ["42 (sleep) S", null],
    ["", null],
    ["42 (sleep) S 41 0 40", null],
  ];
  for (const [stat, want] of cases) assert.equal(groupOfStat(stat), want, stat);
});

test("shouldKillGroup kills a live group that is not the server's and whose leader is gone or leads it", () => {
  const facts = (over: Partial<LeftoverFacts>): LeftoverFacts => ({ isAlive: true, leaderGroup: 500, ownGroups: [1, 2, 3], ...over });
  const cases: ReadonlyArray<[string, number | null, LeftoverFacts, boolean]> = [
    ["leader leads the group", 500, facts({}), true],
    ["leader is gone, members live", 500, facts({ leaderGroup: null }), true],
    ["no group id", null, facts({}), false],
    ["group is dead", 500, facts({ isAlive: false }), false],
    ["pid reused by a member of another group", 500, facts({ leaderGroup: 9 }), false],
    ["the server's own process", 1, facts({ leaderGroup: null }), false],
    ["the server's parent", 2, facts({ leaderGroup: null }), false],
    ["the server's group", 3, facts({ leaderGroup: null }), false],
    ["own group unknown", 500, facts({ ownGroups: [1, 2, null] }), true],
  ];
  for (const [name, pgid, f, want] of cases) assert.equal(shouldKillGroup(pgid, f), want, name);
});

test("isVerifyProofFor / verifyProofVars: a verify record is proof only when it passed at the PR head", () => {
  const rec = (over: Partial<{ ok: boolean; head: string; reason: string; tail: string }> = {}) =>
    ({ ok: true, reason: "verify passed", head: "888bcbb1234567890", tail: "4300 passed", ...over });
  const full = "888bcbb1234567890";
  const cases: ReadonlyArray<[string, string | null, ReturnType<typeof rec> | null, boolean]> = [
    ["same head", full, rec(), true],
    ["short sha of the same commit", "888bcbb", rec(), true],
    ["upper case", "888BCBB1234567890", rec(), true],
    ["another head", "aaaaaaa1234567890", rec(), false],
    ["too short to tell", "888bcb", rec({ head: "888bcb" }), false],
    ["failed record", full, rec({ ok: false, reason: "verify exit 2" }), false],
    ["no record", full, null, false],
    ["no PR head", null, rec(), false],
  ];
  for (const [name, head, record, want] of cases) assert.equal(isVerifyProofFor(head, record), want, name);

  const proof = verifyProofVars(full, rec());
  assert.deepEqual([proof.verifyHead, proof.verifyTail], [full, "4300 passed"]);
  assert.match(proof.verifyResult, /^passed at the PR head/);
  for (const [head, record, why] of [
    ["aaaaaaa1234567890", rec(), "not at the PR head"], [full, rec({ ok: false, reason: "verify exit 2" }), "failed: verify exit 2"],
  ] as const) {
    const v = verifyProofVars(head, record);
    assert.ok(v.verifyResult.includes(why) && v.verifyResult.endsWith("not proof") && v.verifyTail === "", v.verifyResult);
  }
  assert.match(verifyProofVars(full, null).verifyResult, /not proof$/);
  const long = verifyProofVars(full, rec({ tail: `${"x".repeat(5000)}END` }));
  assert.ok(long.verifyTail.endsWith("END") && long.verifyTail.length <= VERIFY_PROOF_TAIL_CHARS + 1);
});

test("walkthroughHeadNote / walkthroughHeadOf: the PR head rides in a build plan's reason; none, or an old journal, is no head", () => {
  assert.equal(walkthroughHeadNote("abc1234"), "head abc1234");
  assert.equal(walkthroughHeadNote(null), "");
  assert.equal(walkthroughHeadNote(""), "");
  assert.equal(walkthroughHeadOf("head abc1234"), "abc1234");
  for (const note of ["", "head ", "the PR url has no number"]) assert.equal(walkthroughHeadOf(note), null, note);
});
