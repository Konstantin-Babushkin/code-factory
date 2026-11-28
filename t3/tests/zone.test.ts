import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_TIMEZONE, isKnownZone, localDateFormatter, zoneFormatter } from "../workflows/lib/zone.ts";

const at = (iso: string): number => Date.parse(iso);

test("the default zone is Asia/Singapore", () => {
  assert.equal(DEFAULT_TIMEZONE, "Asia/Singapore");
});

test("isKnownZone accepts IANA zones and rejects anything else", () => {
  const cases: ReadonlyArray<[string, boolean]> = [["UTC", true], ["America/New_York", true], ["Europe/Berln", false], ["", false]];
  for (const [zone, expected] of cases) assert.equal(isKnownZone(zone), expected, zone);
});

test("localDateFormatter gives the local date in the zone, in the default zone for an unknown one", () => {
  const instant = at("2026-11-26T23:30:00Z");
  assert.equal(localDateFormatter("UTC")(instant), "2026-11-26");
  assert.equal(localDateFormatter("America/New_York")(instant), "2026-11-26");
  assert.equal(localDateFormatter("Asia/Singapore")(instant), "2026-11-27");
  assert.equal(localDateFormatter("No/Such_Zone")(instant), "2026-11-27");
});

test("zoneFormatter formats parts in the zone, in the default zone for an unknown one", () => {
  const hourOf = (zone: string): string =>
    zoneFormatter("en-GB", zone, { hour: "2-digit", hourCycle: "h23" }).formatToParts(at("2026-11-26T23:30:00Z"))
      .find((p) => p.type === "hour")!.value;
  assert.equal(hourOf("UTC"), "23");
  assert.equal(hourOf("No/Such_Zone"), hourOf(DEFAULT_TIMEZONE));
});
