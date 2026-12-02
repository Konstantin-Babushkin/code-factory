import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

import {
  CRON_HOLDER, isCronShift, isThreadIdle, shiftAt, threadAction, watcherSettings, watcherStartBrief, watcherThreadKey, watcherThreadTitle,
  watcherWakeMessage,
  type ActiveShift, type ShiftOverride, type ShiftSchedule, type ShiftWindow, type ThreadAction, type ThreadSighting,
} from "../workflows/lib/policy.ts";

const NIGHT: ShiftWindow = { name: "night", from: "22:00", to: "08:00" };
const DAY: ShiftWindow = { name: "day", from: "08:00", to: "22:00" };
const SGT: ShiftSchedule = { timeZone: "Asia/Singapore", shifts: [NIGHT, DAY] };
const DAY_ONLY: ShiftSchedule = { timeZone: "Asia/Singapore", shifts: [DAY] };
const NEW_YORK: ShiftSchedule = { timeZone: "America/New_York", shifts: [NIGHT, DAY] };

const at = (iso: string): Date => new Date(iso);
const cron = (name: string, date: string): ActiveShift => ({ name, holder: CRON_HOLDER, date });

test("the schedule's shift is held by cron, and a night shift keeps the date it started on", () => {
  const cases: ReadonlyArray<[string, string, ActiveShift]> = [
    ["the start minute of night is night", "2026-11-28T14:00:00Z", cron("night", "2026-11-28")],
    ["the minute before night is still day", "2026-11-28T13:59:00Z", cron("day", "2026-11-28")],
    ["after midnight the night shift keeps yesterday's date", "2026-11-28T16:00:00Z", cron("night", "2026-11-28")],
    ["the last minute of night keeps yesterday's date", "2026-11-28T23:59:00Z", cron("night", "2026-11-28")],
    ["the end minute of night is day: end exclusive", "2026-11-29T00:00:00Z", cron("day", "2026-11-29")],
    ["the start minute of day is day", "2026-11-28T00:00:00Z", cron("day", "2026-11-28")],
  ];
  for (const [name, now, want] of cases) assert.deepEqual(shiftAt(at(now), SGT, null), want, name);
});

test("an instant in no scheduled shift has no shift", () => {
  assert.equal(shiftAt(at("2026-11-28T15:00:00Z"), DAY_ONLY, null), null);
});

test("shifts follow the clock of the zone across a DST change", () => {
  const cases: ReadonlyArray<[string, string, ActiveShift]> = [
    ["01:59 EST before the jump is night of the day before", "2027-03-14T06:59:00Z", cron("night", "2027-03-13")],
    ["03:00 EDT after the jump is the same night shift", "2027-03-14T07:00:00Z", cron("night", "2027-03-13")],
    ["08:00 EDT starts the day shift", "2027-03-14T12:00:00Z", cron("day", "2027-03-14")],
    ["21:59 EDT is day", "2027-03-15T01:59:00Z", cron("day", "2027-03-14")],
    ["22:00 EDT is night of that date", "2027-03-15T02:00:00Z", cron("night", "2027-03-14")],
  ];
  for (const [name, now, want] of cases) assert.deepEqual(shiftAt(at(now), NEW_YORK, null), want, name);
});

test("a manual override that has not expired decides the holder", () => {
  const live = (holder: string): ShiftOverride => ({ until: "2026-11-29T00:00:00Z", holder });
  const night = "2026-11-28T16:00:00Z";
  const cases: ReadonlyArray<[string, ShiftSchedule, ShiftOverride, ActiveShift]> = [
    ["cron inside a shift keeps the shift name", SGT, live("cron"), cron("night", "2026-11-28")],
    ["a thread id takes the shift from cron", SGT, live("thr-1"), { name: "night", holder: "thr-1", date: "2026-11-28" }],
    ["none switches the shift off", SGT, live("none"), { name: "night", holder: "none", date: "2026-11-28" }],
    ["an override without until never expires", SGT, { until: null, holder: "none" }, { name: "night", holder: "none", date: "2026-11-28" }],
    ["cron outside every shift is the manual shift", DAY_ONLY, live("cron"), { name: "manual", holder: "cron", date: "2026-11-29" }],
  ];
  for (const [name, schedule, override, want] of cases) assert.deepEqual(shiftAt(at(night), schedule, override), want, name);
});

test("an override that is expired or unreadable is ignored", () => {
  const now = "2026-11-28T16:00:00Z";
  const cases: ReadonlyArray<[string, ShiftOverride]> = [
    ["until in the past", { until: "2026-11-28T15:59:59Z", holder: "none" }],
    ["until exactly now", { until: now, holder: "none" }],
    ["until not a date", { until: "tomorrow", holder: "none" }],
  ];
  for (const [name, override] of cases) assert.deepEqual(shiftAt(at(now), SGT, override), cron("night", "2026-11-28"), name);
  assert.equal(shiftAt(at("2026-11-28T15:00:00Z"), DAY_ONLY, { until: "2026-11-28T14:00:00Z", holder: "cron" }), null);
});

test("only a shift held by cron makes the clock act", () => {
  assert.equal(isCronShift(null), false);
  assert.equal(isCronShift(cron("night", "2026-11-28")), true);
  assert.equal(isCronShift({ name: "night", holder: "none", date: "2026-11-28" }), false);
  assert.equal(isCronShift({ name: "night", holder: "thr-1", date: "2026-11-28" }), false);
});

test("watcher.json: a valid file is read, every malformed one names its problem", () => {
  const good = { instanceId: "claudeAgent", model: "claude-opus-5-5", shifts: [NIGHT, DAY] };
  assert.deepEqual(watcherSettings(good), {
    ok: true, value: { model: { instanceId: "claudeAgent", model: "claude-opus-5-5" }, shifts: [NIGHT, DAY] },
  });
  const cases: ReadonlyArray<[string, unknown, string]> = [
    ["not an object", "x", "instanceId"],
    ["no instanceId", { ...good, instanceId: " " }, "instanceId"],
    ["no model", { ...good, model: 3 }, "model"],
    ["no shifts", { ...good, shifts: [] }, "shifts must be a non-empty list"],
    ["shifts not a list", { ...good, shifts: {} }, "shifts must be a non-empty list"],
    ["shift not an object", { ...good, shifts: [null] }, "shifts[0].name"],
    ["bad name", { ...good, shifts: [{ ...NIGHT, name: "Night Shift" }] }, "shifts[0].name"],
    ["bad from", { ...good, shifts: [NIGHT, { ...DAY, from: "8:00" }] }, "shifts[1].from"],
    ["hour 24", { ...good, shifts: [{ ...NIGHT, to: "24:00" }] }, "shifts[0].to"],
    ["empty window", { ...good, shifts: [{ ...NIGHT, to: "22:00" }] }, "starts and ends at 22:00"],
    ["duplicate names", { ...good, shifts: [NIGHT, { ...DAY, name: "night" }] }, "unique"],
  ];
  for (const [name, raw, mention] of cases) {
    const got = watcherSettings(raw);
    assert.equal(got.ok, false, name);
    assert.ok(!got.ok && got.reason.includes(mention), `${name}: ${JSON.stringify(got)}`);
  }
});

test("what a tick does with the shift's thread follows what it saw of it", () => {
  const cases: ReadonlyArray<[string, ThreadSighting, ThreadAction]> = [
    ["no thread stored for the shift: start one", "none", "start"],
    ["a stored thread that is idle: wake it", "idle", "wake"],
    ["a stored thread in a turn: send nothing, no pile-up", "busy", "skip-busy"],
    ["a stored thread the server does not know: start a new one", "gone", "restart"],
    ["a stored thread the server could not be asked about: do not start a second watcher", "unreadable", "skip-unreadable"],
  ];
  for (const [name, sighting, want] of cases) assert.equal(threadAction(sighting), want, name);
});

test("a thread is idle only when its turn has ended and nothing is open on it", () => {
  const thread = (status: string, hasActiveRun = false, pendingRequests = 0) => ({ status, hasActiveRun, pendingRequests });
  const cases: ReadonlyArray<[string, ReturnType<typeof thread>, boolean]> = [
    ["completed", thread("completed"), true],
    ["failed turn takes a message", thread("failed"), true],
    ["interrupted turn takes a message", thread("interrupted"), true],
    ["running is in a turn", thread("running"), false],
    ["waiting on a background task is busy", thread("waiting"), false],
    ["a status nobody has seen is busy", thread("starting"), false],
    ["an empty status is busy", thread(""), false],
    ["completed with an active run is busy", thread("completed", true), false],
    ["completed with an open request is busy", thread("completed", false, 1), false],
  ];
  for (const [name, t, want] of cases) assert.equal(isThreadIdle(t), want, name);
});

test("the shift's thread has one store key and one title per shift and date", () => {
  assert.equal(watcherThreadKey(cron("night", "2026-11-28")), "cf/watcher/thread/night/2026-11-28");
  assert.equal(watcherThreadKey(cron("day", "2026-11-29")), "cf/watcher/thread/day/2026-11-29");
  assert.equal(watcherThreadTitle(cron("night", "2026-11-28")), "cf-watcher: night 2026-11-28");
});

test("the wake message is `wake: tick at <iso>`", () => {
  assert.equal(watcherWakeMessage("2026-11-28T16:00:00.000Z"), "wake: tick at 2026-11-28T16:00:00.000Z");
});

test("the start brief gives the whole role: shift, skill, wake rule, human messages, log and report keys, restart", () => {
  const brief = watcherStartBrief(cron("night", "2026-11-28"), "2026-11-28T16:00:00.000Z");
  for (const part of [
    "whole shift `night` of 2026-11-28", "holder `cron`", ".ai_skills/watcher/SKILL.md", "origin/main", "wake: tick at <iso>",
    "A message from a human", "cf/watcher/log/night/2026-11-28", "cf/watcher/report/night/2026-11-28", "watcher.json", "alerts.json",
    "read the shift log first", "tick at 2026-11-28T16:00:00.000Z",
  ]) assert.ok(brief.includes(part), part);
});

// Stryker runs the tests from a sandbox copy under t3/.stryker-tmp, so the skill is found by walking up, not by a fixed `../..`.
const readWatcherSkill = (): string => {
  let dir = dirname(fileURLToPath(import.meta.url));
  while (!existsSync(join(dir, ".ai_skills", "watcher", "SKILL.md"))) {
    const parent = dirname(dir);
    assert.notEqual(parent, dir, "no .ai_skills/watcher/SKILL.md above the tests");
    dir = parent;
  }
  return readFileSync(join(dir, ".ai_skills", "watcher", "SKILL.md"), "utf8");
};

test("the watcher skill reports an ended shift that has no log with `no watcher thread ran`", () => {
  const skill = readWatcherSkill();
  for (const part of [
    "has no log key and no report key",
    '"did":[],"open":["no watcher thread ran"],"forTheHuman":[]}',
    "history is never backfilled",
    "Skip the report when you are not the holder.",
  ]) assert.ok(skill.includes(part), part);
});
