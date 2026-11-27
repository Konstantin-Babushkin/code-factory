import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";

import {
  branchFor, bullets, changesRequestedSince, cut, debtTitle, debtToStart, fill, gateDecision,
  parseDebtItem,
  isLiveStatus, isReviewCapReached, isSameModel, isSha, isUsageLimit, nextRunning, slugify, tail, taskId, withId, withoutId,
  checksVerdict, duplicateWorkflows, effectiveGateMode, holdRecord, holdTransition, isHeld, latestRegistered, registerSince, liveDirName, liveTail, LIVE_TAIL_LIMIT,
  mergeOutcome, missingWorkflows, parseRegistered, pickRevertPr, shellArgs, revertArgs, workflowVersions, yoloSettings,
  pauseRemainingMinutes, pauseWaitMinutes, PAUSE_RECHECK_MINUTES,
  type GateMode, type Hold,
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

test("nextRunning: joins when there is room, drops ended runs, idempotent", () => {
  const live = new Set(["a", "b", "me"]);
  const cases: ReadonlyArray<[ReadonlyArray<string>, number, ReadonlyArray<string>]> = [
    [[], 1, ["me"]],
    [["a"], 1, ["a"]],
    [["a"], 2, ["a", "me"]],
    [["gone", "a"], 2, ["a", "me"]],
    [["me"], 1, ["me"]],
    [["a", "b"], 2, ["a", "b"]],
  ];
  for (const [current, max, want] of cases) assert.deepEqual(nextRunning(current, live, "me", max), want);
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
    { state: "CHANGES_REQUESTED", submittedAt: "2026-11-26T10:00:00Z", body: "old" },
    { state: "APPROVED", submittedAt: "2026-11-26T12:00:00Z", body: "ok" },
    { state: "CHANGES_REQUESTED", submittedAt: "2026-11-26T13:00:00Z", body: "", author: { login: "kb" } },
  ];
  assert.equal(changesRequestedSince(reviews, "2026-11-26T11:00:00Z"), "kb: (no summary; see inline comments)");
  assert.equal(changesRequestedSince(reviews, "2026-11-26T14:00:00Z"), null);
  assert.equal(changesRequestedSince(reviews.slice(0, 1), "2026-11-26T09:00:00Z"), "reviewer: old");
});

const keyOf = (f: string) => `cf/r/debt/${f}/`;
const D = "d/";
const item = (severity?: string, effort?: string, date?: string): string =>
  ["# T", severity ? `Severity: ${severity}` : "", effort ? `Effort: ${effort}` : "", date ? `Date: ${date}` : ""].join("\n");
const order = (
  items: Record<string, string>, prefer?: "severity" | "effort", maxQueued = 99,
): ReadonlyArray<string> =>
  debtToStart(Object.keys(items), new Map(Object.entries(items)), new Set(), keyOf, 0, maxQueued, prefer);

test("parseDebtItem severity: first word, case-insensitive, unknown is null", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Severity: must", "must"],
    [" severity:   BLOCKER ", "blocker"],
    ["Severity: nice (for now)", "nice"],
    ["Severity: <blocker | must | nice>", null],
    ["Severity: urgent", null],
    ["Severity:", null],
    ["no label here", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).severity, want, line);
});

test("parseDebtItem effort", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Effort: low", "low"],
    ["Effort: high", "high"],
    ["Severity: must", null],
    ["Effort: <low | high>", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).effort, want, line);
});

test("parseDebtItem filed date: ISO prefix of the value, else null", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Date: 2026-11-09", "2026-11-09"],
    ["Date: 2026-11-09 (filed late)", "2026-11-09"],
    ["Date: soon", null],
    ["Date: YYYY-MM-DD", null],
    ["Date: 2026-13-45", null],
    ["Date: 2026-02-30", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).filed, want, line);
});

test("parseDebtItem: first matching line wins; label only mid-text is ignored", () => {
  assert.equal(parseDebtItem("# T\nSeverity: nice\nSeverity: blocker\n").severity, "nice");
  assert.equal(parseDebtItem("see Severity: must here\n").severity, null);
});

test("debtToStart: unstarted markdown items, up to the cap", () => {
  const files = ["d/b.md", "d/a.md", "d/TEMPLATE.txt", "d/c.md"];
  const texts = new Map(files.map((f) => [f, item("must", "low")] as [string, string]));
  const started = new Set([keyOf("d/a.md")]);
  assert.deepEqual(debtToStart(files, texts, started, keyOf, 0, 1), ["d/b.md"]);
  assert.deepEqual(debtToStart(files, texts, started, keyOf, 0, 5), ["d/b.md", "d/c.md"]);
  assert.deepEqual(debtToStart(files, texts, started, keyOf, 1, 1), []);
  assert.deepEqual(debtToStart(files, texts, started, keyOf, 3, 1), []);
});

test("debtToStart skips files with no text", () => {
  assert.deepEqual(debtToStart(["d/a.md", "d/b.md"], new Map([["d/b.md", item()]]), new Set(), keyOf, 0, 5), ["d/b.md"]);
});

test("debtToStart ranks by severity, then effort, then oldest date, then path", () => {
  const items = {
    [`${D}blocker-high.md`]: item("blocker", "high"),
    [`${D}must-low.md`]: item("must", "low"),
    [`${D}blocker-low.md`]: item("blocker", "low"),
    [`${D}nice-none.md`]: item("nice"),
    [`${D}none-low.md`]: item(undefined, "low"),
  };
  const want = ["blocker-low", "blocker-high", "must-low", "nice-none", "none-low"].map((n) => `${D}${n}.md`);
  assert.deepEqual(order(items), want);
  assert.deepEqual(order(items, "severity"), want);
  assert.deepEqual(order(items, "severity", 1), [want[0]]);
});

test("debtToStart: equal ranks pick the older date; a missing date sorts after any date", () => {
  const items = {
    [`${D}0-undated.md`]: item("must", "low"),
    [`${D}a-newer.md`]: item("must", "low", "2026-02-01"),
    [`${D}b-older.md`]: item("must", "low", "2026-01-01"),
  };
  assert.deepEqual(order(items), [`${D}b-older.md`, `${D}a-newer.md`, `${D}0-undated.md`]);
});

test("debtToStart: a full tie falls back to path order", () => {
  assert.deepEqual(order({ [`${D}b.md`]: item(), [`${D}a.md`]: item() }), [`${D}a.md`, `${D}b.md`]);
});

test("debtToStart prefer=effort: low, high, missing, then severity", () => {
  const items = {
    [`${D}must-high.md`]: item("must", "high"),
    [`${D}nice-low.md`]: item("nice", "low"),
    [`${D}blocker-none.md`]: item("blocker"),
    [`${D}blocker-low.md`]: item("blocker", "low"),
  };
  assert.deepEqual(
    order(items, "effort"),
    ["blocker-low", "nice-low", "must-high", "blocker-none"].map((n) => `${D}${n}.md`),
  );
});

test("debtToStart with no items picks nothing", () => {
  assert.deepEqual(order({}), []);
});

test("debtTitle", () => {
  assert.equal(debtTitle("d/2026-x.md", "Severity: must\n# Flaky rebase\nbody"), "Flaky rebase");
  assert.equal(debtTitle("d/2026-x.md", "no heading"), "2026-x");
});

test("isLiveStatus, isSha", () => {
  for (const [s, want] of [["running", true], ["waiting", true], ["paused", true], ["completed", false], ["stopped", false], [undefined, false]] as const) {
    assert.equal(isLiveStatus(s), want, String(s));
  }
  assert.equal(isSha("a".repeat(40)), true);
  assert.equal(isSha("$Format:%H$"), false);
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
  const list = JSON.stringify([
    { url: "https://x/pull/9", title: 'Revert "Other"', body: "Reverts org/repo#70" },
    { url: "https://x/pull/10", title: 'Revert "T-0108: yolo"', body: "Reverts org/repo#7" },
  ]);
  assert.equal(pickRevertPr(list, "7", "T-0108: yolo"), "https://x/pull/10");
  assert.equal(pickRevertPr(list, "70", "x"), "https://x/pull/9");
  assert.equal(pickRevertPr(JSON.stringify([{ url: "https://x/pull/11", title: 'Revert "T-0108: yolo"', body: "" }]), "7", "T-0108: yolo"), "https://x/pull/11");
  assert.equal(pickRevertPr(list, "71", "nothing"), null);
  assert.equal(pickRevertPr("[]", "7", "t"), null);
  assert.equal(pickRevertPr("not json", "7", "t"), null);
  assert.equal(pickRevertPr(list, "7|.*", "t"), null);
});

test("revertArgs: -m 1 only for a merge commit", () => {
  assert.deepEqual(revertArgs("abc", 2), ["revert", "--no-edit", "-m", "1", "abc"]);
  assert.deepEqual(revertArgs("abc", 1), ["revert", "--no-edit", "abc"]);
});

test("workflowVersions reads name@version from the definitions", () => {
  const src = [
    'const a = workflow("cf", {', "  version: 2,", "  payload: Task,", "}, body);",
    'const b = workflow("cf", { version: 3, payload: T }, body);',
    'workflow("cf-watch", { version: 1, payload: Tick });',
    '// workflow("not-this") is not a definition',
    'workflow("cf-watch", { version: 1, payload: Tick });',
  ].join("\n");
  assert.deepEqual(workflowVersions(src), ["cf-watch@1", "cf@2", "cf@3"]);
  assert.deepEqual(workflowVersions(""), []);
});

test("parseRegistered / latestRegistered / missingWorkflows", () => {
  const ev = (iso: string, list: string[]) => ({
    name: JSON.stringify(["Workflows registered", { directory: "/w", workflows: list }], null, 2),
    timeUnixNano: `${BigInt(Date.parse(iso)) * 1000000n}`,
  });
  const span = (events: unknown[]) => JSON.stringify({ type: "effect-span", events });
  const text = [
    span([ev("2026-11-26T10:00:00Z", ["cf@2"]), ev("2026-11-26T11:00:00Z", ["cf@2", "cf@3", "cf-watch@1"])]),
    span([{ name: JSON.stringify(["Workflows registered later"]), timeUnixNano: "1" }]),
    "not json Workflows registered",
  ].join("\n");
  const all = parseRegistered(text);
  assert.equal(all.length, 2);
  assert.deepEqual(latestRegistered(all, Date.parse("2026-11-26T09:00:00Z"))?.workflows, ["cf@2", "cf@3", "cf-watch@1"]);
  assert.equal(latestRegistered(all, Date.parse("2026-11-26T10:30:00Z"))?.workflows.length, 3);
  assert.equal(latestRegistered(all, Date.parse("2026-11-26T12:00:00Z")), null);
  assert.deepEqual(parseRegistered(""), []);
  assert.deepEqual(missingWorkflows(["cf@2", "cf@3", "cf-debt@1"], ["cf@2", "cf@3"]), ["cf-debt@1"]);
  assert.deepEqual(missingWorkflows(["cf@3"], ["cf@3", "x@1"]), []);
});

test("duplicateWorkflows lists each name@version registered more than once, sorted, once", () => {
  assert.deepEqual(duplicateWorkflows([]), []);
  assert.deepEqual(duplicateWorkflows(["cf@4", "cf-watch@1", "cf-debt@1"]), []);
  assert.deepEqual(duplicateWorkflows(["cf@4", "cf-watch@1", "cf-debt@1", "cf-watch@1"]), ["cf-watch@1"]);
  assert.deepEqual(duplicateWorkflows(["b@1", "a@1", "b@1", "a@1", "b@1"]), ["a@1", "b@1"]);
  assert.deepEqual(duplicateWorkflows(["cf-watch@1", "cf-watch@2"]), []);
});

test("registerSince: only a changed cf.ts makes the loader reload, so only then an event must be newer", () => {
  assert.equal(registerSince("aaa", "aaa", 1000), 0);
  assert.equal(registerSince("aaa", "bbb", 1000), 1000);
  assert.equal(registerSince("", "bbb", 1000), 1000);
  assert.equal(registerSince("", "", 1000), 1000);
});

test("mergeOutcome: merged, conflict (or base moved), everything else is a person's call", () => {
  const pr = (state: string, mergeable: string, mergeStateStatus: string) => JSON.stringify({ state, mergeable, mergeStateStatus });
  const conflictText = "Pull Request has merge conflicts";
  const cases: ReadonlyArray<[string, string, string, string]> = [
    [pr("MERGED", "UNKNOWN", "UNKNOWN"), "", "merged", "merged elsewhere"],
    [pr("OPEN", "CONFLICTING", "DIRTY"), "", "conflict", "conflicts with the base"],
    [pr("OPEN", "CONFLICTING", "BLOCKED"), "", "conflict", "mergeable alone decides"],
    [pr("OPEN", "MERGEABLE", "DIRTY"), "", "conflict", "dirty alone decides"],
    [pr("OPEN", "MERGEABLE", "BEHIND"), "", "conflict", "base moved"],
    [pr("open", "conflicting", "dirty"), "", "conflict", "case does not matter"],
    [pr("OPEN", "UNKNOWN", "UNKNOWN"), conflictText, "conflict", "still unknown, refusal says merge conflicts"],
    [pr("open", "unknown", "unknown"), "Merge Conflicts!", "conflict", "refusal text case does not matter"],
    [pr("OPEN", "UNKNOWN", "UNKNOWN"), "base branch policy prohibits the merge", "other", "unknown, other refusal"],
    [pr("OPEN", "UNKNOWN", "UNKNOWN"), "", "other", "unknown, no refusal text"],
    [pr("OPEN", "MERGEABLE", "BLOCKED"), "", "other", "blocked by a rule"],
    [pr("OPEN", "MERGEABLE", "BLOCKED"), conflictText, "other", "conflict text only counts while mergeable is unknown"],
    [pr("OPEN", "MERGEABLE", "UNSTABLE"), "", "other", "unstable"],
    [pr("OPEN", "MERGEABLE", "CLEAN"), "", "other", "refused though clean"],
    [pr("CLOSED", "CONFLICTING", "DIRTY"), "", "other", "closed PR"],
    [pr("CLOSED", "UNKNOWN", "UNKNOWN"), conflictText, "other", "closed PR with conflict text"],
    [JSON.stringify({}), conflictText, "other", "no fields"],
    ["null", "", "other", "null"],
    ["", conflictText, "other", "empty output"],
    ["not json", conflictText, "other", "gh error text"],
  ];
  for (const [json, refusal, want, why] of cases) assert.equal(mergeOutcome(json, refusal), want, why);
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
