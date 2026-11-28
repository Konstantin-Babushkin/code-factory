import assert from "node:assert/strict";
import { test } from "node:test";

import * as watch from "../workflows/lib/watch.ts";

test("settings alert: once per changed rejected set, a cleared set only refreshes the record", () => {
  const tz: ReadonlyArray<watch.CheckedField> = ["timezone"];
  const both: ReadonlyArray<watch.CheckedField> = ["timezone", "workHours"];
  const cases: ReadonlyArray<[string, string | null, ReadonlyArray<watch.CheckedField>, "rejected" | "none"]> = [
    ["first bad set", null, tz, "rejected"],
    ["after an ok record", "ok", tz, "rejected"],
    ["same set again", "timezone", tz, "none"],
    ["a different set", "timezone", both, "rejected"],
    ["set cleared", "timezone", [], "none"],
    ["nothing recorded, nothing bad", null, [], "none"],
    ["bad again after being cleared", "ok", both, "rejected"],
  ];
  for (const [name, prev, rejected, want] of cases) assert.equal(watch.settingsTransition(prev, rejected), want, name);
  assert.equal(watch.settingsRecord([]), "ok");
  assert.equal(watch.settingsRecord(["timezone", "reminderEvery"]), "timezone,reminderEvery");
  assert.equal(watch.ledgerAction(watch.settingsTransition("timezone", []), "timezone", watch.settingsRecord([])), "record");
  assert.equal(watch.ledgerAction(watch.settingsTransition("timezone", ["timezone"]), "timezone", watch.settingsRecord(["timezone"])), "none");
  assert.equal(watch.formatSettingsRejected(["timezone", "reminderEvery"]),
    "[CFG] alerts.json: bad timezone, reminderEvery\ndefault used: timezone=Asia/Singapore, reminderEvery=30 minutes");
});
