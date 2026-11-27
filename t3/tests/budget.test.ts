import assert from "node:assert/strict";
import { test } from "node:test";

import {
  budgetNote, budgetPauseReason, budgetSettings, budgetStopReason, budgetVerdict, dayBounds, dedupeUsage, DEFAULT_PRICES,
  isBudgetOn, isSameLocalDay, laterPause, nextLocalMidnight, parseUsageLine, priceTable, spendOf, taskDirId, usageUsd,
  type Budget, type TaggedUsage, type Usage,
} from "../workflows/lib/budget.ts";
import { at, line, SG } from "./transcript-lines.ts";

const usage = (over: Partial<Usage> = {}): Usage => ({
  id: "m1", model: "claude-opus-5-5", at: at("2026-11-26T10:00:00Z"), input: 0, output: 0, write5m: 0, write1h: 0, read: 0, ...over,
});

test("budgetSettings: missing, null, mistyped and non-positive limits are off", () => {
  const cases: ReadonlyArray<[unknown, Budget]> = [
    [undefined, { perTask: null, perDay: null }],
    [{}, { perTask: null, perDay: null }],
    [{ budgetUsd: { perTask: null, perDay: null } }, { perTask: null, perDay: null }],
    [{ budgetUsd: { perTask: 5, perDay: 20.5 } }, { perTask: 5, perDay: 20.5 }],
    [{ budgetUsd: { perTask: "5", perDay: 0 } }, { perTask: null, perDay: null }],
    [{ budgetUsd: { perTask: -1, perDay: Infinity } }, { perTask: null, perDay: null }],
    [{ budgetUsd: 7 }, { perTask: null, perDay: null }],
  ];
  for (const [raw, want] of cases) assert.deepEqual(budgetSettings(raw), want);
  assert.equal(isBudgetOn({ perTask: null, perDay: null }), false);
  assert.equal(isBudgetOn({ perTask: 1, perDay: null }), true);
  assert.equal(isBudgetOn({ perTask: null, perDay: 1 }), true);
});

test("parseUsageLine reads usage with the cache tiers", () => {
  assert.deepEqual(parseUsageLine(line()), {
    id: "msg_1", model: "claude-opus-5-5", at: at("2026-11-26T17:04:08.583Z"),
    input: 2, output: 370, write5m: 0, write1h: 20291, read: 28435,
  });
  const mixed = parseUsageLine(line({}, { cache_creation: { ephemeral_5m_input_tokens: 5, ephemeral_1h_input_tokens: 7 } }));
  assert.equal(mixed?.write5m, 5);
  assert.equal(mixed?.write1h, 7);
});

test("parseUsageLine: no cache split counts every write as 1 hour", () => {
  const u = parseUsageLine(line({}, { cache_creation: undefined, cache_creation_input_tokens: 100 }));
  assert.equal(u?.write5m, 0);
  assert.equal(u?.write1h, 100);
});

test("parseUsageLine skips what is not a priced assistant line", () => {
  const bad: ReadonlyArray<string> = [
    "",
    "{not json",
    "[]",
    JSON.stringify({ type: "user", timestamp: "2026-11-26T17:04:08Z", message: {} }),
    line({ timestamp: "yesterday" }),
    line({ timestamp: undefined }),
    JSON.stringify({ type: "assistant", timestamp: "2026-11-26T17:04:08Z", message: { id: "m", model: "x" } }),
    JSON.stringify({ type: "assistant", timestamp: "2026-11-26T17:04:08Z", message: { id: "m", usage: { input_tokens: 1 } } }),
    JSON.stringify({ type: "assistant", timestamp: "2026-11-26T17:04:08Z", message: { model: "x", usage: { input_tokens: 1 } } }),
  ];
  for (const b of bad) assert.equal(parseUsageLine(b), null, b);
});

test("dedupeUsage keeps the first line of each message id", () => {
  const list = [usage({ id: "a", output: 1 }), usage({ id: "b" }), usage({ id: "a", output: 99 })];
  assert.deepEqual(dedupeUsage(list).map((u) => [u.id, u.output]), [["a", 1], ["b", 0]]);
});

test("usageUsd prices every token class, the cache tiers apart", () => {
  const u = usage({ input: 1e6, output: 1e6, write5m: 1e6, write1h: 1e6, read: 1e6 });
  const opus = usageUsd(u, DEFAULT_PRICES);
  assert.equal(opus.usd, 4 + 20 + 5 + 8 + 0.2);
  assert.equal(opus.isUnknown, false);
  assert.equal(usageUsd({ ...u, model: "claude-sonnet-5-5" }, DEFAULT_PRICES).usd, 2 + 10 + 2.5 + 4 + 0.1);
});

test("usageUsd: an unknown model counts at the dearest price and is flagged only with tokens", () => {
  const u = usage({ model: "claude-future", output: 1e6 });
  assert.deepEqual(usageUsd(u, DEFAULT_PRICES), { usd: 20, isUnknown: true });
  assert.deepEqual(usageUsd(usage({ model: "<synthetic>" }), DEFAULT_PRICES), { usd: 0, isUnknown: false });
});

test("priceTable: config entries override and extend, bad ones are ignored", () => {
  const t = priceTable({
    "claude-opus-5-5": { input: 1, output: 2, cacheWrite1h: 9 },
    "other-model": { input: 10, output: 50 },
    broken: { input: "1" },
  });
  assert.deepEqual(t["claude-opus-5-5"], { input: 1, output: 2, cacheWrite5m: 1.25, cacheWrite1h: 9, cacheRead: 0.1 });
  assert.deepEqual(t["other-model"], { input: 10, output: 50, cacheWrite5m: 12.5, cacheWrite1h: 20, cacheRead: 1 });
  assert.equal(t.broken, undefined);
  assert.deepEqual(t["claude-sonnet-5-5"], DEFAULT_PRICES["claude-sonnet-5-5"]);
  assert.deepEqual(priceTable(null), DEFAULT_PRICES);
});

test("the real T-0108 shape: one message line repeated per content block is priced once", () => {
  const l = line();
  const u = [l, l, l].map((x) => parseUsageLine(x) as Usage);
  const one = usageUsd(u[0], DEFAULT_PRICES).usd;
  assert.ok(Math.abs(one - (2 * 4 + 370 * 20 + 20291 * 8 + 28435 * 0.2) / 1e6) < 1e-12);
  const s = spendOf(u.map((x) => ({ ...x, task: "T-0108" })), DEFAULT_PRICES, ["T-0108"], at("2026-11-26T17:10:00Z"), SG);
  assert.ok(Math.abs(s.tasks["T-0108"] - one) < 1e-12);
});

test("taskDirId matches the cf-T-NNNN- infix only", () => {
  const dir = (id: string) => `-home-factory--t3-worktrees-code-factory-${id}-cf-3-yolo-mod-188e62c6fd42e36c`;
  assert.equal(taskDirId(dir("cf-T-0108")), "T-0108");
  assert.equal(taskDirId("cf-T-0101-x"), "T-0101");
  assert.equal(taskDirId(dir("cf-T-01011")), "T-01011");
  assert.equal(taskDirId("-home-factory--t3-worktrees-code-factory-t3-da1d18dd"), null);
  assert.equal(taskDirId("-factory-repos-code-factory"), null);
  assert.equal(taskDirId("-x-acf-T-0101-y"), null);
});

test("spendOf: per task id, per local day, in the alerts time zone", () => {
  const tag = (task: string, id: string, iso: string): TaggedUsage => ({ ...usage({ id, at: at(iso), output: 1e6 }), task });
  const list = [
    tag("T-0101", "a", "2026-11-26T15:59:00Z"), // 23:59 on the 26th in Singapore
    tag("T-0101", "b", "2026-11-26T16:00:00Z"), // 00:00 on the 27th
    tag("T-01011", "c", "2026-11-27T01:00:00Z"),
    tag("T-0102", "d", "2026-11-26T20:00:00Z"),
    tag("T-0102", "d", "2026-11-26T20:00:01Z"), // repeated message
  ];
  const now = at("2026-11-26T23:00:00Z"); // 07:00 on the 27th in Singapore
  const s = spendOf(list, DEFAULT_PRICES, ["T-0101", "T-0102"], now, SG);
  assert.deepEqual(s.tasks, { "T-0101": 40, "T-0102": 20 });
  assert.equal(s.dayUsd, 60); // b, c and d are on the 27th; a is on the 26th
  const later = at("2026-11-27T02:00:00Z"); // still the 27th in Singapore; the 27th has just begun in UTC
  assert.equal(spendOf(list, DEFAULT_PRICES, ["T-0101"], later, SG).dayUsd, 60);
  assert.equal(spendOf(list, DEFAULT_PRICES, ["T-0101"], later, "UTC").dayUsd, 20);
});

test("spendOf names the unknown models once", () => {
  const list: TaggedUsage[] = [
    { ...usage({ id: "a", model: "zz", output: 1 }), task: "T-0001" },
    { ...usage({ id: "b", model: "zz", output: 1 }), task: "T-0001" },
    { ...usage({ id: "c", model: "aa", output: 1 }), task: "T-0001" },
  ];
  assert.deepEqual(spendOf(list, DEFAULT_PRICES, ["T-0001"], at("2026-11-26T10:00:00Z"), SG).unknownModels, ["aa", "zz"]);
  assert.equal(budgetNote(["aa", "zz"]), "unpriced models counted at the dearest known price: aa, zz");
  assert.equal(budgetNote([]), "");
});

test("isSameLocalDay across the UTC date boundary", () => {
  assert.equal(isSameLocalDay(at("2026-11-26T15:59:59Z"), at("2026-11-26T01:00:00Z"), SG), true);
  assert.equal(isSameLocalDay(at("2026-11-26T16:00:00Z"), at("2026-11-26T15:59:59Z"), SG), false);
  assert.equal(isSameLocalDay(at("2026-11-26T23:30:00Z"), at("2026-11-27T00:30:00Z"), "UTC"), false);
  assert.equal(isSameLocalDay(at("2026-11-26T23:30:00Z"), at("2026-11-27T00:30:00Z"), SG), true);
  assert.equal(isSameLocalDay(at("2026-11-26T23:30:00Z"), at("2026-11-27T04:00:00Z"), "America/New_York"), true);
  // an invalid zone falls back to the default one instead of throwing
  assert.equal(isSameLocalDay(at("2026-11-26T15:59:59Z"), at("2026-11-26T01:00:00Z"), "No/Such_Zone"), true);
});

test("nextLocalMidnight is the next 00:00 in the zone, as an ISO instant", () => {
  const cases: ReadonlyArray<[string, string, string]> = [
    ["2026-11-26T17:30:00Z", SG, "2026-11-27T16:00:00.000Z"], // 01:30 on the 27th in Singapore -> 00:00 on the 28th
    ["2026-11-26T15:59:59Z", SG, "2026-11-26T16:00:00.000Z"], // one second before local midnight
    ["2026-11-26T16:00:00Z", SG, "2026-11-27T16:00:00.000Z"], // exactly local midnight: the next one
    ["2026-11-26T23:30:00Z", "UTC", "2026-11-27T00:00:00.000Z"], // UTC date boundary
    ["2026-11-26T23:30:00Z", "America/New_York", "2026-11-27T05:00:00.000Z"],
    ["2026-03-08T12:00:00Z", "America/New_York", "2026-03-09T04:00:00.000Z"], // the day clocks go forward: 23 h
    ["2026-11-01T12:00:00Z", "America/New_York", "2026-11-02T05:00:00.000Z"], // the day clocks go back: 25 h
    ["2026-11-26T17:00:00Z", "Asia/Kolkata", "2026-11-26T18:30:00.000Z"], // half-hour offset
  ];
  for (const [now, zone, want] of cases) assert.equal(nextLocalMidnight(at(now), zone), want, `${now} ${zone}`);
});

test("dayBounds gives the local day of now", () => {
  const b = dayBounds(at("2026-11-26T17:30:00Z"), SG);
  assert.equal(new Date(b.start).toISOString(), "2026-11-26T16:00:00.000Z");
  assert.equal(new Date(b.end).toISOString(), "2026-11-27T16:00:00.000Z");
});

test("laterPause never shortens an existing pause", () => {
  assert.equal(laterPause(null, "2026-11-27T16:00:00.000Z"), "2026-11-27T16:00:00.000Z");
  assert.equal(laterPause("2026-11-26T18:00:00.000Z", "2026-11-27T16:00:00.000Z"), "2026-11-27T16:00:00.000Z");
  assert.equal(laterPause("2026-11-29T18:00:00.000Z", "2026-11-27T16:00:00.000Z"), "2026-11-29T18:00:00.000Z");
});

test("budgetVerdict", () => {
  const off: Budget = { perTask: null, perDay: null };
  const both: Budget = { perTask: 5, perDay: 20 };
  const cases: ReadonlyArray<[Budget, number, number, string]> = [
    [off, 1e6, 1e6, "ok"],
    [both, 4.99, 19.99, "ok"],
    [both, 5, 1, "stop-task"],
    [both, 1, 20, "pause-day"],
    [both, 6, 21, "stop-task"],
    [{ perTask: 5, perDay: null }, 1, 1e6, "ok"],
    [{ perTask: null, perDay: 20 }, 1e6, 19, "ok"],
    [{ perTask: null, perDay: 20 }, 0, 20.01, "pause-day"],
  ];
  for (const [b, task, day, want] of cases) assert.equal(budgetVerdict(b, task, day), want, JSON.stringify([b, task, day]));
});

test("reasons name the spend and the limit", () => {
  assert.equal(budgetStopReason(5.014, 5), "spend limit: task spent $5.01, per-task limit $5.00");
  assert.match(budgetPauseReason(20.5, 20), /\$20\.50 spent today.*per-day limit \$20\.00/);
});
