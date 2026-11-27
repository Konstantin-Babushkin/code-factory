import assert from "node:assert/strict";
import { test } from "node:test";

import {
  chooseRegistration, duplicateWorkflows, latestRegistered, missingWorkflows, parseRegistrationRecord, registerSince,
  registrationRecordText, workflowVersions,
} from "../workflows/lib/livecheck.ts";
import type { RegisteredEvent } from "../workflows/lib/ports/t3log.ts";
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

const EVENT: RegisteredEvent = { kind: "registered", atMs: Date.parse("2026-11-27T06:00:00Z"), workflows: ["cf@6", "cf-watch@1"] };
const RECORD = { workflowsHash: "aaa", atMs: Date.parse("2026-11-27T04:00:00Z"), workflows: ["cf@6", "cf-debt@1"] };
const saved = (record = RECORD) => ({ state: "saved", record }) as const;

const CHOOSE_CASES: ReadonlyArray<[string, Parameters<typeof chooseRegistration>, ReturnType<typeof chooseRegistration>]> = [
  ["an event in the log is used", [EVENT, { state: "absent" }, "aaa", 0],
    { source: "event", atMs: EVENT.atMs, workflows: EVENT.workflows }],
  ["no event and a record with the deployed hash: the record stands in, with its time and list", [null, saved(), "aaa", 0],
    { source: "record", atMs: RECORD.atMs, workflows: RECORD.workflows }],
  ["no event and a record with another hash is rejected", [null, saved(), "bbb", 0], { source: "none", reason: "other-hash" }],
  ["no event and no record fails as no record", [null, { state: "absent" }, "aaa", 0], { source: "none", reason: "no-record" }],
  ["no event and an unreadable record fails as unreadable", [null, { state: "unreadable" }, "aaa", 0],
    { source: "none", reason: "unreadable-record" }],
  ["a reload is expected and only a record exists: the record never satisfies the wait", [null, saved(), "aaa", 1000],
    { source: "none", reason: "reload-expected" }],
  ["a reload is expected and nothing is saved: still waits for an event", [null, { state: "absent" }, "aaa", 1000],
    { source: "none", reason: "reload-expected" }],
  ["a reload is expected and an event arrived: the event is used", [EVENT, saved(), "aaa", 1000],
    { source: "event", atMs: EVENT.atMs, workflows: EVENT.workflows }],
  ["an event and a record with the deployed hash: the event wins", [EVENT, saved(), "aaa", 0],
    { source: "event", atMs: EVENT.atMs, workflows: EVENT.workflows }],
  ["an event and a record with another hash: the event wins", [EVENT, saved(), "bbb", 0],
    { source: "event", atMs: EVENT.atMs, workflows: EVENT.workflows }],
];
for (const [name, args, want] of CHOOSE_CASES) {
  test(`chooseRegistration: ${name}`, () => assert.deepEqual(chooseRegistration(...args), want));
}

test("a record written by registrationRecordText reads back as the same record", () => {
  assert.deepEqual(parseRegistrationRecord(registrationRecordText(RECORD)), saved());
  assert.equal(registrationRecordText(RECORD), `{"workflows_hash":"aaa","at_ms":${RECORD.atMs},"workflows":["cf@6","cf-debt@1"]}\n`);
});

const UNREADABLE: ReadonlyArray<[string, string]> = [
  ["empty text", ""],
  ["text that is not JSON", "{"],
  ["a JSON null", "null"],
  ["a JSON string", '"x"'],
  ["no hash", '{"at_ms":1,"workflows":[]}'],
  ["an empty hash", '{"workflows_hash":"","at_ms":1,"workflows":[]}'],
  ["a hash that is not text", '{"workflows_hash":5,"at_ms":1,"workflows":[]}'],
  ["a time that is not a number", '{"workflows_hash":"a","at_ms":"1","workflows":[]}'],
  ["no time", '{"workflows_hash":"a","workflows":[]}'],
  ["no list", '{"workflows_hash":"a","at_ms":1}'],
  ["a list that is not an array", '{"workflows_hash":"a","at_ms":1,"workflows":"cf@6"}'],
  ["a list with a non-text entry", '{"workflows_hash":"a","at_ms":1,"workflows":["cf@6",2]}'],
];
for (const [name, text] of UNREADABLE) {
  test(`parseRegistrationRecord: ${name} is unreadable`, () => assert.deepEqual(parseRegistrationRecord(text), { state: "unreadable" }));
}

test("parseRegistrationRecord: no file is absent, an empty list is a valid record", () => {
  assert.deepEqual(parseRegistrationRecord(null), { state: "absent" });
  assert.deepEqual(parseRegistrationRecord('{"workflows_hash":"a","at_ms":1,"workflows":[]}'),
    saved({ workflowsHash: "a", atMs: 1, workflows: [] }));
});
