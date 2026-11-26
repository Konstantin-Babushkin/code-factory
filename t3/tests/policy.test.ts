import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";

import {
  alertSettings, attemptNote, cut, deliveryOutcome, diskTransition, formatNewQuestion, formatPause, formatReminders,
  formatStopped, formatPaused, isDigestDue, isImageStale, isInWorkHours, isLiveStatus, isRecentlyEnded, isReminderDue,
  isSha, ledgerKey, parseEvery, parseLoadFailures, parseQuestions, pauseRecord, pauseRemainingMinutes, pauseTransition, pauseWaitMinutes, PAUSE_RECHECK_MINUTES, questionId,
  remindersFor, TELEGRAM_LIMIT, type OpenQuestion, type Timing,
  branchFor, bullets, changesRequestedSince, debtTitle, debtToStart, fill, gateDecision,
  parseDebtItem,
  isReviewCapReached, isSameModel, isUsageLimit, nextRunning, slugify, tail, taskId, withId, withoutId,
  checksVerdict, effectiveGateMode, formatHold, holdRecord, holdTransition, isHeld, latestRegistered, registerSince, liveDirName, liveTail, LIVE_TAIL_LIMIT,
  mergeOutcome, missingWorkflows, parseRegistered, pickRevertPr, shellArgs, revertArgs, workflowVersions, yoloSettings,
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

const SGT = "Asia/Singapore";
const at = (iso: string) => new Date(iso);

test("questionId: re-asks of one PR commit are one question", () => {
  const cases: ReadonlyArray<[string, string, unknown, string]> = [
    ["r1", "human-1", { commit: "abc" }, "r1/review/abc"],
    ["r1", "human-2", { commit: "abc" }, "r1/review/abc"],
    ["r1", "human-3", { commit: "def" }, "r1/review/def"],
    ["r1", "human-1", {}, "r1/human-1"],
    ["r1", "human-1", null, "r1/human-1"],
    ["r1", "spec-gate-1", { text: "x" }, "r1/spec-gate-1"],
    ["r1", "spec-gate-2", { text: "x" }, "r1/spec-gate-2"],
    ["r1", "implement#2/failed", { reason: "x" }, "r1/implement#2/failed"],
    ["r1", "human-x", { commit: "abc" }, "r1/human-x"],
  ];
  for (const [run, name, data, want] of cases) assert.equal(questionId(run, name, data), want, name);
});

test("ledgerKey keeps safe characters only", () => {
  assert.equal(ledgerKey("r1/implement#2/failed"), "r1/implement_2/failed");
  assert.equal(ledgerKey("r1/review/abc123"), "r1/review/abc123");
});

test("parseEvery", () => {
  const cases: ReadonlyArray<[string, number]> = [
    ["30 minutes", 1800000], ["1 minute", 60000], ["2 hours", 7200000], ["1 hour", 3600000], [" 45  Minutes ", 2700000],
    ["0 minutes", 1800000], ["soon", 1800000], ["", 1800000], ["30", 1800000], ["5 days", 1800000],
  ];
  for (const [text, want] of cases) assert.equal(parseEvery(text), want, text);
  assert.equal(parseEvery("bad", 5), 5);
});

test("isInWorkHours", () => {
  const cases: ReadonlyArray<[string, string, string, boolean, string]> = [
    // UTC+8: 01:00Z is 09:00 local
    ["2026-11-26T00:59:00Z", "09:00-21:00", SGT, false, "just before start"],
    ["2026-11-26T01:00:00Z", "09:00-21:00", SGT, true, "start inclusive"],
    ["2026-11-26T12:59:00Z", "09:00-21:00", SGT, true, "last minute"],
    ["2026-11-26T13:00:00Z", "09:00-21:00", SGT, false, "end exclusive"],
    ["2026-11-26T20:00:00Z", "09:00-21:00", SGT, false, "04:00 local"],
    // Europe/Berlin: 09:00 local is 08:00Z in winter (CET) and 07:00Z in summer (CEST)
    ["2026-03-28T07:30:00Z", "09:00-21:00", "Europe/Berlin", false, "before DST: 08:30 CET"],
    ["2026-03-28T08:00:00Z", "09:00-21:00", "Europe/Berlin", true, "before DST: 09:00 CET"],
    ["2026-03-29T06:30:00Z", "09:00-21:00", "Europe/Berlin", false, "DST day: 08:30 CEST"],
    ["2026-03-29T07:00:00Z", "09:00-21:00", "Europe/Berlin", true, "DST day: 09:00 CEST"],
    ["2026-10-24T06:30:00Z", "09:00-21:00", "Europe/Berlin", false, "summer: 08:30 CEST"],
    ["2026-10-24T07:00:00Z", "09:00-21:00", "Europe/Berlin", true, "summer: 09:00 CEST"],
    ["2026-10-25T07:30:00Z", "09:00-21:00", "Europe/Berlin", false, "back day: 08:30 CET"],
    ["2026-10-25T08:00:00Z", "09:00-21:00", "Europe/Berlin", true, "back day: 09:00 CET"],
    // crossing midnight
    ["2026-11-26T13:59:00Z", "22:00-06:00", SGT, false, "21:59 local"],
    ["2026-11-26T14:00:00Z", "22:00-06:00", SGT, true, "22:00 local"],
    ["2026-11-26T20:00:00Z", "22:00-06:00", SGT, true, "04:00 local"],
    ["2026-11-26T21:59:00Z", "22:00-06:00", SGT, true, "05:59 local"],
    ["2026-11-26T22:00:00Z", "22:00-06:00", SGT, false, "06:00 local, end exclusive"],
    // bad input falls back to the defaults
    ["2026-11-26T01:00:00Z", "nonsense", SGT, true, "default hours"],
    ["2026-11-26T01:00:00Z", "09:00-21:00", "Not/AZone", true, "default zone"],
    ["2026-11-26T10:00:00Z", "00:00-00:00", SGT, true, "all day"],
  ];
  for (const [when, hours, zone, want, why] of cases) assert.equal(isInWorkHours(at(when), hours, zone), want, why);
});

test("isReminderDue", () => {
  const now = Date.parse("2026-11-26T10:30:00Z");
  const cases: ReadonlyArray<[string | null, boolean, boolean, string]> = [
    ["2026-11-26T10:00:00Z", true, true, "exactly due"],
    ["2026-11-26T10:00:40Z", true, true, "a minute of slack"],
    ["2026-11-26T10:05:00Z", true, false, "too soon"],
    ["2026-11-26T09:00:00Z", false, false, "outside working hours"],
    [null, true, true, "never sent"],
    ["garbage", true, true, "unreadable time"],
  ];
  for (const [last, inHours, want, why] of cases) assert.equal(isReminderDue(last, now, 1800000, inHours), want, why);
});

const timing = (now: string, prevPass: string | null): Timing =>
  ({ now: at(now), prevPass, everyMs: 1800000, workHours: "09:00-21:00", timeZone: SGT });

test("isDigestDue and remindersFor", () => {
  const open = [{ id: "a", lastSentAt: "2026-11-25T14:00:00Z" }, { id: "b", lastSentAt: "2026-11-26T01:03:00Z" }];
  // 01:05Z = 09:05 local; previous pass 00:55Z = 08:55 local (outside)
  assert.equal(isDigestDue(timing("2026-11-26T01:05:00Z", "2026-11-26T00:55:00Z")), true);
  assert.equal(isDigestDue(timing("2026-11-26T01:05:00Z", null)), true);
  assert.equal(isDigestDue(timing("2026-11-26T01:10:00Z", "2026-11-26T01:05:00Z")), false);
  assert.equal(isDigestDue(timing("2026-11-26T14:00:00Z", "2026-11-26T13:55:00Z")), false);
  assert.deepEqual(remindersFor(open, timing("2026-11-26T01:05:00Z", "2026-11-26T00:55:00Z")), { mode: "digest", ids: ["a", "b"] });
  assert.deepEqual(remindersFor(open, timing("2026-11-26T01:35:00Z", "2026-11-26T01:30:00Z")), { mode: "reminder", ids: ["a", "b"] });
  assert.deepEqual(remindersFor(open, timing("2026-11-26T01:10:00Z", "2026-11-26T01:05:00Z")), { mode: "reminder", ids: ["a"] });
  assert.deepEqual(remindersFor(open, timing("2026-11-26T01:04:00Z", "2026-11-26T01:03:00Z")), { mode: "reminder", ids: ["a"] });
  assert.deepEqual(remindersFor(open, timing("2026-11-26T14:00:00Z", "2026-11-26T13:55:00Z")), { mode: "none", ids: [] });
  assert.deepEqual(remindersFor([], timing("2026-11-26T01:05:00Z", null)), { mode: "none", ids: [] });
  assert.deepEqual(remindersFor([open[1]!], timing("2026-11-26T01:10:00Z", "2026-11-26T01:05:00Z")), { mode: "none", ids: [] });
});

test("pauseTransition and pauseRecord", () => {
  const now = Date.parse("2026-11-26T10:00:00Z");
  const on = { until: "2026-11-26T12:00:00Z", reason: "usage limit" };
  const past = { until: "2026-11-26T09:00:00Z", reason: "usage limit" };
  const cases: ReadonlyArray<[string | null, typeof on | null, string]> = [
    [null, null, "none"], [null, past, "none"], [null, on, "on"],
    ["off", null, "none"], ["off", on, "on"], ["off", past, "none"],
    [`on:${on.until}`, on, "none"], ["on:2026-11-26T11:00:00Z", on, "none"],
    [`on:${on.until}`, null, "off"], [`on:${on.until}`, past, "off"],
  ];
  for (const [prev, pause, want] of cases) assert.equal(pauseTransition(prev, pause, now), want, `${prev} ${pause?.until}`);
  assert.equal(pauseRecord(on, now), `on:${on.until}`);
  assert.equal(pauseRecord(past, now), "off");
  assert.equal(pauseRecord(null, now), "off");
});

test("diskTransition", () => {
  const cases: ReadonlyArray<[string | null, number, string]> = [
    [null, 5, "none"], [null, 0.5, "low"], ["ok", 0.5, "low"], ["low", 0.5, "none"],
    ["low", 5, "recovered"], ["ok", 5, "none"], ["ok", 1, "none"], ["ok", 0.99, "low"],
  ];
  for (const [prev, free, want] of cases) assert.equal(diskTransition(prev, free, 1), want, `${prev} ${free}`);
});

test("deliveryOutcome", () => {
  const cases: ReadonlyArray<[Parameters<typeof deliveryOutcome>[0], string]> = [
    [{ kind: "response", status: 200, ok: true }, "recorded"],
    [{ kind: "response", status: 200, ok: false }, "retry"],
    [{ kind: "response", status: 400, ok: false }, "retry"],
    [{ kind: "response", status: 429, ok: true }, "retry"],
    [{ kind: "response", status: 500, ok: false }, "retry"],
    [{ kind: "error" }, "retry"],
    [{ kind: "logged" }, "recorded"],
  ];
  for (const [attempt, want] of cases) assert.equal(deliveryOutcome(attempt), want, JSON.stringify(attempt));
  assert.equal(attemptNote({ kind: "response", status: 403, ok: false }), "telegram 403 not ok");
});

test("isLiveStatus, isRecentlyEnded, isSha, isImageStale", () => {
  for (const [s, want] of [["running", true], ["waiting", true], ["paused", true], ["completed", false], ["stopped", false], [undefined, false]] as const) {
    assert.equal(isLiveStatus(s), want, String(s));
  }
  const now = Date.parse("2026-11-26T12:00:00Z");
  assert.equal(isRecentlyEnded("2026-11-26T01:00:00Z", now, 24 * 3600000), true);
  assert.equal(isRecentlyEnded("2026-11-25T11:00:00Z", now, 24 * 3600000), false);
  assert.equal(isRecentlyEnded(null, now, 24 * 3600000), false);
  assert.equal(isSha("a".repeat(40)), true);
  assert.equal(isSha("$Format:%H$"), false);
  const secs = (iso: string) => String(Date.parse(iso) / 1000);
  assert.equal(isImageStale(`${secs("2026-11-26T09:00:00Z")}\n${secs("2026-11-26T11:50:00Z")}\n`, now, 2 * 3600000), true);
  assert.equal(isImageStale(`${secs("2026-11-26T10:30:00Z")}\n`, now, 2 * 3600000), false);
  assert.equal(isImageStale("", now, 2 * 3600000), false);
});

test("alertSettings fills defaults and ignores unknown fields", () => {
  const defaults = {
    telegramTokenFile: null, chatId: null, reminderEvery: "30 minutes", workHours: "09:00-21:00",
    timezone: "Asia/Singapore", diskMinFreeGb: 1, diskPath: "/factory",
  };
  assert.deepEqual(alertSettings({}), defaults);
  assert.deepEqual(alertSettings(null), defaults);
  assert.deepEqual(
    alertSettings({ telegramTokenFile: "/run/secrets/t", chatId: "-1", questionStaleHours: 0 }),
    { ...defaults, telegramTokenFile: "/run/secrets/t", chatId: "-1" },
  );
  assert.equal(alertSettings({ diskMinFreeGb: "x", timezone: 5 }).diskMinFreeGb, 1);
  assert.equal(alertSettings({ diskMinFreeGb: 2.5 }).diskMinFreeGb, 2.5);
});

const raw = (name: string, data: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
  runId: "r1", name, kind: "review", askedAt: "2026-11-26T10:00:00Z", thread: "t",
  request: { title: "Draft PR ready", choices: ["merge", "changes", "close"], choiceDetails: [], links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], kind: "review", data, ...extra },
});

test("parseQuestions", () => {
  const long = "x".repeat(2000);
  const qs = parseQuestions(JSON.stringify([
    raw("human-1", { summary: long, commit: "abc" }),
    raw("spec-gate-1", { text: "the spec" }, { links: [] }),
    raw("implement/failed", { reason: "boom" }),
    { runId: "r2" },
  ]));
  assert.ok(qs);
  assert.equal(qs.length, 3);
  assert.equal(qs[0]!.id, "r1/review/abc");
  assert.equal(qs[0]!.excerpt.length, 600);
  assert.deepEqual(qs[0]!.choices, ["merge", "changes", "close"]);
  assert.deepEqual(qs[0]!.links, [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }]);
  assert.equal(qs[1]!.excerpt, "the spec");
  assert.equal(qs[2]!.excerpt, "boom");
  assert.deepEqual(parseQuestions("[]"), []);
  assert.equal(parseQuestions("Error: no server"), null);
  assert.equal(parseQuestions("{}"), null);
  assert.equal(parseQuestions(`warning\n${JSON.stringify([raw("human-1", {})])}\n`)?.length, 1);
});

const question: OpenQuestion = {
  id: "r1/review/abc", runId: "r1", name: "human-1", title: "Draft PR ready", choices: ["merge", "changes", "close"],
  links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], excerpt: "Adds the thing.",
};

test("message formatting", () => {
  const fresh = formatNewQuestion("T-0106 title", question);
  for (const part of ["T-0106 title", "human-1", "Draft PR ready", "merge | changes | close", "Adds the thing.", "Pull request: https://github.com/o/r/pull/7"]) {
    assert.ok(fresh.includes(part), part);
  }
  const bare = formatNewQuestion("T", { ...question, choices: [], links: [], excerpt: "" });
  assert.equal(bare, "cf: new question on T (human-1)\nDraft PR ready");
  const items = [{ runTitle: "A", q: question }, { runTitle: "B", q: { ...question, name: "spec-gate-1", title: "Spec?" } }];
  const digest = formatReminders(items, true);
  assert.ok(digest.startsWith("cf: good morning, 2 open question(s)"));
  assert.ok(digest.includes("A (human-1)") && digest.includes("B (spec-gate-1)") && digest.includes("Spec?"));
  assert.ok(formatReminders(items, false).startsWith("cf: 2 question(s) still open"));
  assert.equal(formatStopped("T-1 t", "id1", "cancelled by human"), "cf: T-1 t stopped: cancelled by human. t3 workflow show id1");
  assert.equal(formatPaused("T-1 t", "id1", "verify failed"), "cf: T-1 t is paused (verify failed). t3 workflow show id1");
  const pause = { until: "2026-11-26T12:00:00Z", reason: "usage limit" };
  assert.equal(formatPause("on", pause, null), "cf: usage pause on until 2026-11-26T12:00:00Z: usage limit");
  assert.equal(formatPause("off", null, `on:${pause.until}`), "cf: usage pause is off (was until 2026-11-26T12:00:00Z)");
});

test("messages are cut to the Telegram limit", () => {
  const huge = { ...question, title: "t".repeat(5000), excerpt: "e".repeat(5000) };
  assert.equal(formatNewQuestion("T", huge).length, TELEGRAM_LIMIT);
  assert.equal(formatReminders([{ runTitle: "T", q: huge }], false).length, TELEGRAM_LIMIT);
  assert.equal(formatStopped("T", "id", "d".repeat(5000)).length, TELEGRAM_LIMIT);
  assert.equal(cut("abcdef", 4), "abc…");
  assert.equal(cut("abc", 4), "abc");
});

test("parseLoadFailures reads the T3 log event", () => {
  const ev = (iso: string, message: string, file: string) => ({
    name: JSON.stringify(["A workflow definitions file was not loaded", { message, file, line: 3 }], null, 2),
    timeUnixNano: `${BigInt(Date.parse(iso)) * 1000000n}`,
    attributes: {},
  });
  const span = (events: unknown[]) => JSON.stringify({ type: "effect-span", name: "WorkflowRuntime.reload", events });
  const text = [
    span([ev("2026-11-26T10:00:00Z", "SyntaxError: bad\n at x", "cf.ts"), ev("2026-11-26T10:06:00Z", "later", "cf-b.ts")]),
    JSON.stringify({ type: "effect-span", name: "other", events: [] }),
    "not json was not loaded",
    span([{ name: JSON.stringify(["something else"]), timeUnixNano: "1" }]),
  ].join("\n");
  assert.deepEqual(parseLoadFailures(text, Date.parse("2026-11-26T09:59:00Z")), [
    { file: "cf.ts", reason: "SyntaxError: bad" }, { file: "cf-b.ts", reason: "later" },
  ]);
  assert.deepEqual(parseLoadFailures(text, Date.parse("2026-11-26T10:05:00Z")), [{ file: "cf-b.ts", reason: "later" }]);
  assert.deepEqual(parseLoadFailures("", 0), []);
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

test("formatHold names the repo, reason and revert PR", () => {
  const on = formatHold("on", "radar", HOLD, null);
  for (const part of ["radar", "live test failed", "revert PR https://x/pull/8", "PR https://x/pull/7", "cf unhold radar"]) assert.ok(on.includes(part), part);
  assert.ok(formatHold("on", "radar", { ...HOLD, pr: null, revertPr: null }, null).includes("no revert PR"));
  const off = formatHold("off", "radar", null, holdRecord(HOLD));
  assert.ok(off.includes("radar") && off.includes("off") && off.includes(HOLD.since));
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
