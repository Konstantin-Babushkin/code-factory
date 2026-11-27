import assert from "node:assert/strict";
import { test } from "node:test";

import {
  alertSettings, attemptNote, deliveryOutcome, diskTransition, formatHold, formatNewQuestion, formatPause, formatPaused,
  formatReminders, formatStopped, isDigestDue, isImageStale, isInWorkHours, isRecentlyEnded, isReminderDue, ledgerKey,
  parseEvery, parseLoadFailures, parseQuestions, pauseRecord, pauseTransition, questionId, remindersFor, TELEGRAM_LIMIT,
  type OpenQuestion, type Timing,
} from "../workflows/lib/watch.ts";
import { DEFAULT_TIMEZONE, holdRecord, type Hold } from "../workflows/lib/policy.ts";

const HOLD: Hold = { since: "2026-11-26T10:00:00.000Z", reason: "live test failed", pr: "https://x/pull/7", revertPr: "https://x/pull/8", runId: "r1" };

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
  assert.equal(alertSettings({}).timezone, DEFAULT_TIMEZONE);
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

test("formatHold names the repo, reason and revert PR", () => {
  const on = formatHold("on", "radar", HOLD, null);
  for (const part of ["radar", "live test failed", "revert PR https://x/pull/8", "PR https://x/pull/7", "cf unhold radar"]) assert.ok(on.includes(part), part);
  assert.ok(formatHold("on", "radar", { ...HOLD, pr: null, revertPr: null }, null).includes("no revert PR"));
  const off = formatHold("off", "radar", null, holdRecord(HOLD));
  assert.ok(off.includes("radar") && off.includes("off") && off.includes(HOLD.since));
});
