import assert from "node:assert/strict";
import { test } from "node:test";

import {
  duplicateWorkflows, latestRegistered, missingWorkflows, registerSince, workflowVersions,
} from "../workflows/lib/livecheck.ts";
import { loadFailure, registered } from "./server-log-lines.ts";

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

test("latestRegistered: the newest registration at or after the time, whatever the order of the events", () => {
  const events = [
    registered("2026-11-26T11:00:00Z", ["cf@2", "cf@3", "cf-watch@1"]),
    registered("2026-11-26T10:00:00Z", ["cf@2"]),
    loadFailure("2026-11-26T11:30:00Z", "cf.ts", "bad"),
  ];
  const since = (iso: string) => latestRegistered(events, Date.parse(iso));
  assert.deepEqual(since("2026-11-26T09:00:00Z")?.workflows, ["cf@2", "cf@3", "cf-watch@1"]);
  assert.deepEqual(since("2026-11-26T11:00:00Z")?.workflows, ["cf@2", "cf@3", "cf-watch@1"]);
  assert.equal(since("2026-11-26T10:30:00Z")?.workflows.length, 3);
  assert.equal(since("2026-11-26T11:00:00.001Z"), null);
  assert.equal(latestRegistered([], 0), null);
  assert.equal(latestRegistered(events.slice(2), 0), null, "a load failure is not a registration");
});

test("latestRegistered: of two registrations at one instant the later in the list stands", () => {
  const first = registered("2026-11-26T10:00:00Z", ["a@1"]);
  const second = registered("2026-11-26T10:00:00Z", ["b@1"]);
  assert.deepEqual(latestRegistered([first, second], 0), second);
});

test("missingWorkflows lists what is expected and not registered", () => {
  assert.deepEqual(missingWorkflows(["cf@2", "cf@3", "cf-debt@1"], ["cf@2", "cf@3"]), ["cf-debt@1"]);
  assert.deepEqual(missingWorkflows(["cf@3"], ["cf@3", "x@1"]), []);
});

test("duplicateWorkflows lists each name@version registered more than once, sorted, once", () => {
  assert.deepEqual(duplicateWorkflows([]), []);
  assert.deepEqual(duplicateWorkflows(["cf@6", "cf-watch@1", "cf-debt@1"]), []);
  assert.deepEqual(duplicateWorkflows(["cf@6", "cf-watch@1", "cf-debt@1", "cf-watch@1"]), ["cf-watch@1"]);
  assert.deepEqual(duplicateWorkflows(["b@1", "a@1", "b@1", "a@1", "b@1"]), ["a@1", "b@1"]);
  assert.deepEqual(duplicateWorkflows(["cf-watch@1", "cf-watch@2"]), []);
});

test("registerSince: only a changed cf.ts makes the loader reload, so only then an event must be newer", () => {
  assert.equal(registerSince("aaa", "aaa", 1000), 0);
  assert.equal(registerSince("aaa", "bbb", 1000), 1000);
  assert.equal(registerSince("", "bbb", 1000), 1000);
  assert.equal(registerSince("", "", 1000), 1000);
});
