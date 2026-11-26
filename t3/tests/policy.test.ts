import assert from "node:assert/strict";
import { test } from "node:test";

import {
  branchFor, bullets, changesRequestedSince, debtTitle, debtToStart, fill, gateDecision, isAlertDue,
  parseDebtItem,
  isReviewCapReached, isSameModel, isUsageLimit, nextRunning, slugify, tail, taskId, withId, withoutId,
  type GateMode,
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

test("isAlertDue", () => {
  const cases: ReadonlyArray<[string, string, number, boolean]> = [
    ["paused", "verify-1-1-1", 0, true],
    ["waiting", "human-1", 9, true],
    ["waiting", "human-1", 7, false],
    ["waiting", "spec-gate-1", 8, true],
    ["waiting", "implement/failed", 8, true],
    ["waiting", "agent implement", 20, false],
    ["running", "human-1", 20, false],
  ];
  for (const [status, detail, age, want] of cases) assert.equal(isAlertDue(status, detail, age, 8), want, `${status} ${detail}`);
});
