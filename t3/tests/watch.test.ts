import assert from "node:assert/strict";
import { test } from "node:test";

import {
  alertSettings, attemptNote, deliveryOutcome, diskRecord, diskTransition, formatDisk, formatHold, formatImageStale, formatLoadFailure,
  formatNewQuestion, formatPause, formatPaused, formatReminders, formatStopped, isDigestDue, isImageStale, isInWorkHours,
  homeRepo, isRecentlyEnded, isReminderDue, ledgerAction, ledgerKey, loadFailuresSince, openQuestion, parseEvery, pauseRecord, pauseTransition,
  prunableLedgerKeys, questionId, remindersFor, type CheckedField, type OpenQuestion, type Timing,
} from "../workflows/lib/watch.ts";
// Namespace import: on code without watcherStopAlerts the file still loads and the tests below fail, not the whole file.
import * as watch from "../workflows/lib/watch.ts";
import { DEFAULT_TIMEZONE } from "../workflows/lib/budget.ts";
import type { Hold } from "../workflows/lib/policy.ts";
import type { T3Question } from "../workflows/lib/ports/t3cli.ts";
import type { T3LogEvent } from "../workflows/lib/ports/t3log.ts";

const HOLD: Hold = { since: "2026-11-26T10:00:00.000Z", reason: "live test failed", pr: "https://x/pull/7", revertPr: "https://x/pull/8", runId: "r1" };

const SGT = "Asia/Singapore";
const at = (iso: string) => new Date(iso);

test("questionId: re-asks of one PR commit are one question", () => {
  const cases: ReadonlyArray<[string, string, string | null, string]> = [
    ["r1", "human-1", "abc", "r1/review/abc"],
    ["r1", "human-2", "abc", "r1/review/abc"],
    ["r1", "human-3", "def", "r1/review/def"],
    ["r1", "human-1", null, "r1/human-1"],
    ["r1", "spec-gate-1", null, "r1/spec-gate-1"],
    ["r1", "spec-gate-2", null, "r1/spec-gate-2"],
    ["r1", "implement#2/failed", null, "r1/implement#2/failed"],
    ["r1", "human-x", "abc", "r1/human-x"],
    ["r1", "spec-gate-1", "abc", "r1/spec-gate-1"],
  ];
  for (const [run, name, commit, want] of cases) assert.equal(questionId(run, name, commit), want, name);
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

test("diskRecord is low only below the minimum free GB", () => {
  const cases: ReadonlyArray<[string, number, number, string]> = [
    ["below the minimum", 0.99, 1, "low"],
    ["no free space", 0, 1, "low"],
    ["exactly the minimum", 1, 1, "ok"],
    ["above the minimum", 1.01, 1, "ok"],
  ];
  for (const [name, free, min, want] of cases) assert.equal(diskRecord(free, min), want, name);
});

test("diskTransition", () => {
  const cases: ReadonlyArray<[string | null, number, string]> = [
    [null, 5, "none"], [null, 0.5, "low"], ["ok", 0.5, "low"], ["low", 0.5, "none"],
    ["low", 5, "recovered"], ["ok", 5, "none"], ["ok", 1, "none"], ["ok", 0.99, "low"],
  ];
  for (const [prev, free, want] of cases) assert.equal(diskTransition(prev, free, 1), want, `${prev} ${free}`);
});

test("deliveryOutcome and attemptNote", () => {
  const cases: ReadonlyArray<[Parameters<typeof deliveryOutcome>[0], string, string]> = [
    [{ kind: "sent" }, "recorded", "sent"],
    [{ kind: "logged" }, "recorded", "logged"],
    [{ kind: "rejected", status: 200 }, "retry", "telegram 200 not ok"],
    [{ kind: "rejected", status: 403 }, "retry", "telegram 403"],
    [{ kind: "rejected", status: 429 }, "retry", "telegram 429"],
    [{ kind: "rejected", status: 500 }, "retry", "telegram 500"],
    [{ kind: "failed" }, "retry", "send failed"],
  ];
  for (const [result, outcome, note] of cases) {
    assert.equal(deliveryOutcome(result), outcome, JSON.stringify(result));
    assert.equal(attemptNote(result), note, JSON.stringify(result));
  }
});

test("isRecentlyEnded, isImageStale", () => {
  const now = Date.parse("2026-11-26T12:00:00Z");
  assert.equal(isRecentlyEnded("2026-11-26T01:00:00Z", now, 24 * 3600000), true);
  assert.equal(isRecentlyEnded("2026-11-25T11:00:00Z", now, 24 * 3600000), false);
  assert.equal(isRecentlyEnded(null, now, 24 * 3600000), false);
  const secs = (iso: string) => String(Date.parse(iso) / 1000);
  assert.equal(isImageStale(`${secs("2026-11-26T09:00:00Z")}\n${secs("2026-11-26T11:50:00Z")}\n`, now, 2 * 3600000), true);
  assert.equal(isImageStale(`${secs("2026-11-26T10:30:00Z")}\n`, now, 2 * 3600000), false);
  assert.equal(isImageStale("", now, 2 * 3600000), false);
});

test("alertSettings fills defaults and ignores unknown fields", () => {
  const defaults = {
    telegramTokenFile: null, chatId: null, reminderEvery: "30 minutes", workHours: "09:00-21:00",
    timezone: "Asia/Singapore", diskMinFreeGb: 1, diskPath: "/factory", rejected: [],
  };
  assert.deepEqual(alertSettings({}), defaults);
  assert.deepEqual(alertSettings(null), defaults);
  assert.deepEqual(
    alertSettings({ telegramTokenFile: "/run/secrets/t", chatId: "-1", questionStaleHours: 0 }),
    { ...defaults, telegramTokenFile: "/run/secrets/t", chatId: "-1" },
  );
  assert.equal(alertSettings({ diskMinFreeGb: "x", timezone: 5 }).diskMinFreeGb, 1);
  assert.equal(alertSettings({ diskMinFreeGb: 2.5 }).diskMinFreeGb, 2.5);
  assert.equal(alertSettings({}).timezone, DEFAULT_TIMEZONE);
});

test("alertSettings names a malformed timezone, workHours or reminderEvery and uses its default", () => {
  const cases: ReadonlyArray<[string, Record<string, unknown>, ReadonlyArray<CheckedField>]> = [
    ["unknown zone", { timezone: "Europe/Berln" }, ["timezone"]],
    ["zone with a space", { timezone: "Asia Singapore" }, ["timezone"]],
    ["words for the interval", { reminderEvery: "every 5 mins" }, ["reminderEvery"]],
    ["zero interval", { reminderEvery: "0 minutes" }, ["reminderEvery"]],
    ["unit missing", { reminderEvery: "30" }, ["reminderEvery"]],
    ["hours without minutes", { workHours: "9-21" }, ["workHours"]],
    ["hour out of range", { workHours: "25:00-26:00" }, ["workHours"]],
    ["minute out of range", { workHours: "09:60-21:00" }, ["workHours"]],
    ["all three, in the fixed order", { reminderEvery: "x", workHours: "y", timezone: "z" }, ["timezone", "workHours", "reminderEvery"]],
    ["valid values", { timezone: "Europe/Berlin", workHours: "22:00-06:00", reminderEvery: "2 hours" }, []],
    ["missing, empty and non-string values are not rejected", { timezone: "", workHours: 5, reminderEvery: null }, []],
  ];
  for (const [name, raw, want] of cases) assert.deepEqual(alertSettings(raw).rejected, want, name);
  const bad = alertSettings({ timezone: "Europe/Berln", workHours: "9-21", reminderEvery: "soon" });
  assert.deepEqual([bad.timezone, bad.workHours, bad.reminderEvery], [DEFAULT_TIMEZONE, "09:00-21:00", "30 minutes"]);
  const good = alertSettings({ timezone: "Europe/Berlin", workHours: "22:00-06:00", reminderEvery: "2 hours" });
  assert.deepEqual([good.timezone, good.workHours, good.reminderEvery], ["Europe/Berlin", "22:00-06:00", "2 hours"]);
  assert.deepEqual(alertSettings(null).rejected, []);
});

const asked = (over: Partial<T3Question> = {}): T3Question => ({
  runId: "r1", name: "human-1", title: "Draft PR ready", choices: ["merge", "changes", "close"],
  links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], commit: null, detail: "", ...over,
});

test("openQuestion: the identity, the shown fields and a text cut to the excerpt limit", () => {
  const long = openQuestion(asked({ detail: "x".repeat(2000), commit: "abc" }));
  assert.equal(long.id, "r1/review/abc");
  assert.equal(long.excerpt.length, 600);
  assert.equal(openQuestion(asked({ detail: "x".repeat(600) })).excerpt.length, 600);
  assert.deepEqual(long.choices, ["merge", "changes", "close"]);
  assert.deepEqual(long.links, [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }]);
  assert.deepEqual([long.runId, long.name, long.title], ["r1", "human-1", "Draft PR ready"]);
  assert.equal(openQuestion(asked({ name: "spec-gate-1", detail: "the spec" })).excerpt, "the spec");
  assert.equal(openQuestion(asked()).excerpt, "");
});

const question: OpenQuestion = {
  id: "r1/review/abc", runId: "r1", name: "human-1", title: "Draft PR ready", choices: ["merge", "changes", "close"],
  links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], excerpt: "Adds the thing.",
};

const MARKERS = ["[Q]", "[Q×", "[AM]", "[STOP]", "[PAUSED]", "[PAUSE", "[HOLD", "[DISK", "[LOAD]", "[IMG]"];
const assertShape = (text: string, maxLines: number, why: string) => {
  assert.ok(MARKERS.some((m) => text.startsWith(m)), `${why}: starts with a tag: ${text}`);
  assert.ok(text.split("\n").length <= maxLines, `${why}: at most ${maxLines} lines`);
  assert.ok(!text.includes("cf:") && !text.includes("t3 workflow show"), `${why}: no old wording`);
};

test("[Q] new question: tag line, gate and choices, question text or PR link", () => {
  const gate: OpenQuestion = { ...question, name: "spec-gate-1", title: "Approve the spec?", choices: ["approve", "revise"], links: [], excerpt: "Is the scope right?" };
  const cases: ReadonlyArray<[string, string, OpenQuestion, string]> = [
    ["question text on line 3", "T-0106 title", gate, "[Q] T-0106 title\nspec-gate-1: approve | revise\nIs the scope right?"],
    ["no question text: the PR link", "T-0106 title", { ...question, excerpt: "" }, "[Q] T-0106 title\nhuman-1: merge | changes | close\nhttps://github.com/o/r/pull/7"],
    ["text wins over the link", "T-0106 title", { ...question, excerpt: "Merge it?" }, "[Q] T-0106 title\nhuman-1: merge | changes | close\nMerge it?"],
    ["no choices, no text, no link", "T-0106 title", { ...question, choices: [], links: [], excerpt: "" }, "[Q] T-0106 title\nhuman-1"],
    ["only the first link", "T-0106 title", { ...question, excerpt: "", links: [...question.links, { label: "Run", url: "https://x/run" }] }, "[Q] T-0106 title\nhuman-1: merge | changes | close\nhttps://github.com/o/r/pull/7"],
    ["title without a task id", "plain title", gate, "[Q] plain title\nspec-gate-1: approve | revise\nIs the scope right?"],
    ["id without a title", "T-0106", gate, "[Q] T-0106\nspec-gate-1: approve | revise\nIs the scope right?"],
    ["newlines in the text", "T-0106 title", { ...gate, excerpt: "a\n\n b" }, "[Q] T-0106 title\nspec-gate-1: approve | revise\na b"],
  ];
  for (const [why, runTitle, q, want] of cases) {
    const got = formatNewQuestion(runTitle, q);
    assert.equal(got, want, why);
    assertShape(got, 4, why);
  }
});

test("a long run title is cut to 50 chars, a long question to 120, shorter ones stay whole", () => {
  const long = formatNewQuestion(`T-0106 ${"t".repeat(80)}`, { ...question, excerpt: "q".repeat(300) });
  assert.equal(long.split("\n")[0], `[Q] T-0106 ${"t".repeat(49)}…`);
  assert.equal(long.split("\n")[2], `${"q".repeat(119)}…`);
  const exact = formatNewQuestion(`T-0106 ${"t".repeat(50)}`, { ...question, excerpt: "q".repeat(120) });
  assert.equal(exact.split("\n")[0], `[Q] T-0106 ${"t".repeat(50)}`);
  assert.equal(exact.split("\n")[2], "q".repeat(120));
  assertShape(long, 4, "long");
});

test("[Q×N] reminder and [AM] digest: one line per open question, 10 at most, then +N more", () => {
  const two = [
    { runTitle: "T-0106 first", q: question },
    { runTitle: "T-0107 second", q: { ...question, name: "spec-gate-1", choices: ["approve", "revise"] } },
  ];
  assert.equal(formatReminders(two, false), "[Q×2] 2 open\nT-0106 human-1: merge | changes | close\nT-0107 spec-gate-1: approve | revise");
  assert.equal(formatReminders(two, true), "[AM] 2 open\nT-0106 human-1: merge | changes | close\nT-0107 spec-gate-1: approve | revise");
  assert.equal(formatReminders([{ runTitle: "T-0106 first", q: { ...question, choices: [] } }], false), "[Q×1] 1 open\nT-0106 human-1");
  assert.equal(formatReminders([{ runTitle: "plain title", q: question }], false), "[Q×1] 1 open\nplain title human-1: merge | changes | close");
  const many = Array.from({ length: 13 }, (_, i) => ({ runTitle: `T-${String(i).padStart(4, "0")} t`, q: { ...question, choices: ["a"] } }));
  const lines = formatReminders(many, true).split("\n");
  assert.equal(lines.length, 12);
  assert.equal(lines[0], "[AM] 13 open");
  assert.equal(lines[10], "T-0009 human-1: a");
  assert.equal(lines[11], "+3 more");
  assert.equal(formatReminders(many.slice(0, 10), false).split("\n").length, 11);
  assert.equal(formatReminders(many.slice(0, 11), false).split("\n").at(-1), "+1 more");
  assert.ok(formatReminders([{ runTitle: "T-1 t", q: { ...question, choices: ["x".repeat(300)] } }], false).split("\n")[1]!.length <= 120);
  assertShape(formatReminders(many, false), 12, "reminder");
  assertShape(formatReminders(many, true), 12, "digest");
});

test("[STOP] and [PAUSED]: tag line, reason, cf show", () => {
  const cases: ReadonlyArray<[string, string]> = [
    [formatStopped("T-0001 t", "id1", "cancelled by human"), "[STOP] T-0001 t\ncancelled by human\ncf show T-0001"],
    [formatStopped("T-0001 t", "id1", ""), "[STOP] T-0001 t\ncf show T-0001"],
    [formatStopped("plain", "id1", "x"), "[STOP] plain\nx\ncf show id1"],
    [formatStopped("T-0001 t", "id1", "d".repeat(500)), `[STOP] T-0001 t\n${"d".repeat(119)}…\ncf show T-0001`],
    [formatPaused("T-0001 t", "id1", "verify failed"), "[PAUSED] T-0001 t\nverify failed\ncf show T-0001"],
    [formatPaused("T-0001 t", "id1", "multi\nline"), "[PAUSED] T-0001 t\nmulti line\ncf show T-0001"],
  ];
  for (const [got, want] of cases) {
    assert.equal(got, want);
    assertShape(got, 4, want);
  }
});

test("[PAUSE], [HOLD], [DISK], [LOAD], [IMG]: exact shapes, off and ok in the tag", () => {
  const pause = { until: "2026-11-26T12:00:00Z", reason: "usage limit" };
  const cases: ReadonlyArray<[string, string]> = [
    [formatPause("on", pause), "[PAUSE]\nuntil 2026-11-26T12:00:00Z: usage limit"],
    [formatPause("on", null), "[PAUSE]"],
    [formatPause("off", null), "[PAUSE off]"],
    [formatPause("off", pause), "[PAUSE off]"],
    [formatHold("on", "radar", HOLD), "[HOLD] radar\nlive test failed\ncf unhold radar"],
    [formatHold("on", "radar", null), "[HOLD] radar\ncf unhold radar"],
    [formatHold("off", "radar", null), "[HOLD off] radar"],
    [formatHold("off", "radar", HOLD), "[HOLD off] radar"],
    [formatDisk("low", "/factory", 0.456, 1), "[DISK] /factory\n0.46 GB free, min 1"],
    [formatDisk("recovered", "/factory", 2.1, 1), "[DISK ok] /factory\n2.10 GB free"],
    [formatLoadFailure({ file: "cf.ts", reason: "SyntaxError: bad" }), "[LOAD] cf.ts\nSyntaxError: bad"],
    [formatLoadFailure({ file: "cf.ts", reason: "" }), "[LOAD] cf.ts"],
    [formatLoadFailure({ file: "cf.ts", reason: "r".repeat(200) }), `[LOAD] cf.ts\n${"r".repeat(119)}…`],
    [formatImageStale(3, "abcdef0123456789"), "[IMG] origin/main abcdef0\n3 commits behind, oldest > 2 h"],
    [formatImageStale(1, "abcdef0123456789"), "[IMG] origin/main abcdef0\n1 commit behind, oldest > 2 h"],
  ];
  for (const [got, want] of cases) {
    assert.equal(got, want);
    assertShape(got, 4, want);
  }
});

test("loadFailuresSince: the load failures logged at or after the time, with the reason cut to 300", () => {
  const events: ReadonlyArray<T3LogEvent> = [
    { kind: "registered", atMs: Date.parse("2026-11-26T10:03:00Z"), workflows: ["cf@6"] },
    { kind: "loadFailure", atMs: Date.parse("2026-11-26T10:00:00Z"), file: "cf.ts", reason: "SyntaxError: bad" },
    { kind: "loadFailure", atMs: Date.parse("2026-11-26T10:06:00Z"), file: "cf-b.ts", reason: "x".repeat(400) },
  ];
  assert.deepEqual(loadFailuresSince(events, Date.parse("2026-11-26T09:59:00Z")), [
    { file: "cf.ts", reason: "SyntaxError: bad" }, { file: "cf-b.ts", reason: `${"x".repeat(299)}…` },
  ]);
  assert.deepEqual(loadFailuresSince(events, Date.parse("2026-11-26T10:00:00Z")).map((f) => f.file), ["cf.ts", "cf-b.ts"]);
  assert.deepEqual(loadFailuresSince(events, Date.parse("2026-11-26T10:05:00Z")).map((f) => f.file), ["cf-b.ts"]);
  assert.deepEqual(loadFailuresSince(events, Date.parse("2026-11-26T10:07:00Z")), []);
  assert.deepEqual(loadFailuresSince([], 0), []);
});

test("ledgerAction: a move alerts first; no move only refreshes a stale record", () => {
  const cases: ReadonlyArray<[string, string | null, string, "none" | "record" | "deliver"]> = [
    ["on", "off", "on:2026-11-27T10:00:00Z", "deliver"],
    ["low", "ok", "low", "deliver"],
    ["off", null, "off", "deliver"],
    ["none", "ok", "ok", "none"],
    ["none", null, "ok", "record"],
    ["none", "low", "ok", "record"],
    ["none", null, "off", "record"],
  ];
  for (const [move, recorded, current, want] of cases) assert.equal(ledgerAction(move, recorded, current), want, `${move} ${recorded} ${current}`);
});

test("homeRepo: project is required, baseRef defaults to main", () => {
  assert.deepEqual(homeRepo({ project: "/p", baseRef: "dev" }), { project: "/p", baseRef: "dev" });
  assert.deepEqual(homeRepo({ project: "/p" }), { project: "/p", baseRef: "main" });
  assert.deepEqual(homeRepo({ project: "/p", baseRef: "" }), { project: "/p", baseRef: "main" });
  assert.deepEqual(homeRepo({ project: "/p", baseRef: 3 }), { project: "/p", baseRef: "main" });
  assert.equal(homeRepo({ baseRef: "dev" }), null);
  assert.equal(homeRepo({ project: "" }), null);
  assert.equal(homeRepo({ project: 7 }), null);
});

const HEAD = "a".repeat(40);
const OLD_HEAD = "b".repeat(40);
const LEDGER_NOW = Date.parse("2026-11-28T12:00:00Z");
const DAY = 24 * 3600000;
const LEDGER_RUNS = [
  { id: "r-stopped-new", status: "stopped", endedAt: "2026-11-28T01:00:00Z" },
  { id: "r-stopped-old", status: "stopped", endedAt: "2026-11-26T01:00:00Z" },
  { id: "r-paused", status: "paused", endedAt: null },
  { id: "r-running", status: "running", endedAt: null },
  { id: "r-done", status: "completed", endedAt: "2026-11-27T01:00:00Z" },
];

const LOAD_OVERLAP = 30 * 60000;
const LOAD_SINCE = LEDGER_NOW - LOAD_OVERLAP;
const ctx = (head: string | null) => ({ runs: LEDGER_RUNS, now: LEDGER_NOW, stoppedWindowMs: DAY, head, loadScanSinceMs: LOAD_SINCE });
const alertedAt = (ms: number) => `${new Date(ms).toISOString()} [LOAD] cf.ts`;

test("prunableLedgerKeys: only keys whose alert source can no longer fire", () => {
  const cases: ReadonlyArray<[string, string, string | null, boolean]> = [
    ["image of an older head", `image/${OLD_HEAD}`, HEAD, true],
    ["image of the current head", `image/${HEAD}`, HEAD, false],
    ["image while the head is unknown", `image/${OLD_HEAD}`, null, false],
    ["image key that is not a sha", "image/not-a-sha", HEAD, false],
    ["stopped run inside the window", "run/r-stopped-new/stopped", HEAD, false],
    ["stopped run outside the window", "run/r-stopped-old/stopped", HEAD, true],
    ["stopped key of a run that is gone", "run/r-gone/stopped", HEAD, true],
    ["stopped key of a run that runs again", "run/r-running/stopped", HEAD, true],
    ["paused key of a paused run", "run/r-paused/paused-waiting-for-usage", HEAD, false],
    ["paused key of a running run", "run/r-running/paused-waiting-for-usage", HEAD, false],
    ["paused key of an ended run", "run/r-done/paused-waiting-for-usage", HEAD, true],
    ["paused key of a run that is gone", "run/r-gone/paused-x", HEAD, true],
    ["question state", "q/r1/human-1", HEAD, false],
    ["pause record", "pause", HEAD, false],
    ["hold record", "hold/code-factory", HEAD, false],
    ["last pass", "last-pass", HEAD, false],
    ["run key of unknown shape", "run/r-done/other", HEAD, false],
  ];
  for (const [name, key, head, pruned] of cases) {
    assert.deepEqual(prunableLedgerKeys([{ key, value: "x" }], ctx(head)), pruned ? [key] : [], name);
  }
});

test("prunableLedgerKeys: a load key goes once its alert time is before the log scan start", () => {
  const cases: ReadonlyArray<[string, string, boolean]> = [
    ["alerted long before the scan start", alertedAt(LOAD_SINCE - DAY), true],
    ["alerted a moment before the scan start", alertedAt(LOAD_SINCE - 1), true],
    ["alerted exactly at the scan start", alertedAt(LOAD_SINCE), false],
    ["alerted inside the scan window", alertedAt(LOAD_SINCE + 60000), false],
    ["time not readable", "not-a-time [LOAD] cf.ts", false],
    ["empty value", "", false],
  ];
  for (const [name, value, pruned] of cases) {
    assert.deepEqual(prunableLedgerKeys([{ key: "load/cf-ts/boom", value }], ctx(HEAD)), pruned ? ["load/cf-ts/boom"] : [], name);
  }
});

test("loadScanSince: previous pass minus the overlap, now minus the overlap on the first pass", () => {
  assert.equal(watch.loadScanSince("2026-11-28T11:00:00.000Z", LEDGER_NOW, LOAD_OVERLAP), Date.parse("2026-11-28T10:30:00Z"));
  assert.equal(watch.loadScanSince(null, LEDGER_NOW, LOAD_OVERLAP), LOAD_SINCE);
});

test("prunableLedgerKeys: a pruned key could not alert again", () => {
  const entries = [
    "run/r-stopped-new/stopped", "run/r-stopped-old/stopped", `image/${OLD_HEAD}`, `image/${HEAD}`, "load/old/x", "load/new/y",
  ].map((key) => ({ key, value: key === "load/old/x" ? alertedAt(LOAD_SINCE - 1) : alertedAt(LOAD_SINCE) }));
  const pruned = prunableLedgerKeys(entries, ctx(HEAD));
  assert.deepEqual(pruned, ["run/r-stopped-old/stopped", `image/${OLD_HEAD}`, "load/old/x"]);
  const old = LEDGER_RUNS.find((r) => r.id === "r-stopped-old")!;
  assert.equal(isRecentlyEnded(old.endedAt, LEDGER_NOW, DAY), false);

  // The failure was logged at or before its alert time; every later scan starts at or after LOAD_SINCE.
  const failure: T3LogEvent = { kind: "loadFailure", atMs: LOAD_SINCE - 1, file: "old.ts", reason: "x" };
  const nextSince = watch.loadScanSince(new Date(LEDGER_NOW).toISOString(), LEDGER_NOW + 5 * 60000, LOAD_OVERLAP);
  assert.deepEqual(loadFailuresSince([failure], nextSince), []);
});

const IDLE = "no open shift";
const DAY_MS = 24 * 3600000;
const NOW = Date.parse("2026-11-28T10:00:00Z");
const tick = (detail: string, endedAt: string, status = "stopped") => ({ status, detail, endedAt });

test("watcherStopAlerts: only a broken stopped tick alerts, once per reason per local day", () => {
  const keys = (runs: ReadonlyArray<ReturnType<typeof tick>>, zone = "UTC") =>
    watch.watcherStopAlerts(runs, NOW, DAY_MS, zone, IDLE).map((a) => a.key);
  const failed = "watcher agent failed: boom";
  const cases: ReadonlyArray<[string, ReadonlyArray<ReturnType<typeof tick>>, ReadonlyArray<string>]> = [
    ["idle tick (no open shift) never alerts", [tick(IDLE, "2026-11-28T09:40:00Z")], []],
    ["config problem alerts", [tick("cannot read the shift: bad json", "2026-11-28T09:40:00Z")], ["watcher/2026-11-28/cannot-read-the-shift-bad-json-4a50a5dc"]],
    ["failed agent alerts", [tick(failed, "2026-11-28T09:40:00Z")], ["watcher/2026-11-28/watcher-agent-failed-boom-ccbd7b46"]],
    ["same reason, many ticks, same day: one alert", [tick(failed, "2026-11-28T09:40:00Z"), tick(failed, "2026-11-28T09:20:00Z")], ["watcher/2026-11-28/watcher-agent-failed-boom-ccbd7b46"]],
    ["same reason on the next day: new key", [tick(failed, "2026-11-28T09:40:00Z"), tick(failed, "2026-11-27T22:40:00Z")], ["watcher/2026-11-28/watcher-agent-failed-boom-ccbd7b46", "watcher/2026-11-27/watcher-agent-failed-boom-ccbd7b46"]],
    ["two reasons same day: two alerts", [tick(failed, "2026-11-28T09:40:00Z"), tick("cannot read the shift: x", "2026-11-28T09:20:00Z")], ["watcher/2026-11-28/watcher-agent-failed-boom-ccbd7b46", "watcher/2026-11-28/cannot-read-the-shift-x-ef7ff241"]],
    ["running, done and paused runs do not alert", [tick(failed, "2026-11-28T09:40:00Z", "running"), tick(failed, "2026-11-28T09:40:00Z", "done"), tick(failed, "2026-11-28T09:40:00Z", "paused")], []],
    ["a stopped run older than the window does not alert", [tick(failed, "2026-11-27T09:59:00Z")], []],
    ["a stopped run without a reason or end time does not alert", [tick("", "2026-11-28T09:40:00Z"), tick(failed, "")], []],
  ];
  for (const [name, runs, want] of cases) assert.deepEqual(keys(runs), want, name);
});

test("watcherStopAlerts: reasons that share a long prefix each raise their own alert, per day", () => {
  const start = "cannot tend the watcher thread: t3 thread start failed: exit 1";
  const send = "cannot tend the watcher thread: t3 thread send failed: exit 1";
  const keys = (runs: ReadonlyArray<ReturnType<typeof tick>>) => watch.watcherStopAlerts(runs, NOW, DAY_MS, "UTC", IDLE).map((a) => a.key);
  const both = keys([tick(start, "2026-11-28T09:40:00Z"), tick(send, "2026-11-28T09:20:00Z")]);
  assert.equal(both.length, 2);
  assert.equal(new Set(both).size, 2);
  assert.deepEqual(keys([tick(start, "2026-11-28T09:40:00Z"), tick(start, "2026-11-28T09:20:00Z")]).length, 1);
  assert.deepEqual(keys([tick(start, "2026-11-28T09:40:00Z")]), keys([tick(start, "2026-11-28T09:00:00Z")]));
  assert.match(both[0]!, /^watcher\/2026-11-28\/[a-z0-9-]+-[0-9a-f]{8}$/);
});

test("watcherStopAlerts: the day is the local day of the configured zone", () => {
  const run = tick("watcher agent failed: x", "2026-11-28T18:30:00Z");
  assert.equal(watch.watcherStopAlerts([run], NOW + 9 * 3600000, DAY_MS, "Asia/Singapore", IDLE)[0]?.key, "watcher/2026-11-29/watcher-agent-failed-x-bf10c523");
  assert.equal(watch.watcherStopAlerts([run], NOW + 9 * 3600000, DAY_MS, "UTC", IDLE)[0]?.key, "watcher/2026-11-28/watcher-agent-failed-x-bf10c523");
  assert.equal(watch.watcherStopAlerts([run], NOW + 9 * 3600000, DAY_MS, "No/Such_Zone", IDLE)[0]?.key, "watcher/2026-11-29/watcher-agent-failed-x-bf10c523");
});

test("watcherStopAlerts: alert text is the [WATCHER] line with the one-line reason, no cf show", () => {
  const [a] = watch.watcherStopAlerts([tick("watcher agent failed:\nboom", "2026-11-28T09:40:00Z")], NOW, DAY_MS, "UTC", IDLE);
  assert.equal(a?.text, "[WATCHER] tick stopped\nwatcher agent failed: boom");
});
