import assert from "node:assert/strict";
import { test } from "node:test";

import {
  duplicateWorkflows, latestRegistered, missingWorkflows, parseRegistered, registerSince, workflowVersions,
} from "../workflows/lib/livecheck.ts";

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
