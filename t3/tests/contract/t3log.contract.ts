// The contract of the T3 server log port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/t3log.test.ts). What cf-watch and live-check may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { T3LogEvent, T3LogPort } from "../../workflows/lib/ports/t3log.ts";
import { loadFailure, registered } from "../server-log-lines.ts";

// A log file the test lays out: `file` is the name inside the log dir (`server.trace.ndjson`, `server.trace.ndjson.3`).
export type T3LogScene = {
  readonly port: T3LogPort;
  put(file: string, events: ReadonlyArray<T3LogEvent>, modified?: string): void;
  // A file whose lines are not events (other log output, a cut line).
  putNoise(file: string): void;
  putUnreadable(file: string): void;
  // The port of a log dir that cannot be listed.
  readonly unlistable: T3LogPort;
};

export type T3LogSubject = { readonly name: string; readonly open: () => T3LogScene };

const EVER = { modifiedSinceMs: 0 };
const WORKFLOWS = ["cf-watch@1", "cf@5", "cf@6", "cf-debt@1"];
const BOOT = registered("2026-11-27T05:00:00.250Z", WORKFLOWS);
const RELOAD = registered("2026-11-27T06:00:00Z", ["cf@6"]);
const BROKEN = loadFailure("2026-11-27T06:30:00Z", "cf-broken.ts", "SyntaxError: bad");

export const t3LogContract = (subject: T3LogSubject): void => {
  describe(`t3 server log port: ${subject.name}`, () => {
    test("an empty log has no events", () => {
      assert.deepEqual(subject.open().port.events(EVER), []);
    });

    test("registrations and load failures come back typed, to the millisecond", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson", [BOOT, BROKEN]);
      assert.deepEqual(scene.port.events(EVER), [BOOT, BROKEN]);
    });

    test("every rotated file is read, and the events are in time order, not in file order", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson", [BROKEN]);
      scene.put("server.trace.ndjson.1", [RELOAD]);
      scene.put("server.trace.ndjson.10", [BOOT]);
      assert.deepEqual(scene.port.events(EVER), [BOOT, RELOAD, BROKEN]);
    });

    test("only server.trace.ndjson files are read", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson.1", [BOOT]);
      scene.put("other.ndjson", [RELOAD]);
      scene.put("provider.log", [BROKEN]);
      assert.deepEqual(scene.port.events(EVER), [BOOT]);
    });

    test("a file not modified since `modifiedSinceMs` is not read; one modified at that instant or later is", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson.2", [BOOT], "2026-11-27T05:00:00Z");
      scene.put("server.trace.ndjson.1", [RELOAD], "2026-11-27T06:00:00Z");
      scene.put("server.trace.ndjson", [BROKEN], "2026-11-27T07:00:00Z");
      assert.deepEqual(scene.port.events({ modifiedSinceMs: Date.parse("2026-11-27T06:00:00Z") }), [RELOAD, BROKEN]);
      assert.deepEqual(scene.port.events({ modifiedSinceMs: Date.parse("2026-11-27T08:00:00Z") }), []);
    });

    test("a file modified a moment before `modifiedSinceMs` is still read: file times are coarse", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson", [BROKEN], "2026-11-27T06:59:59Z");
      assert.deepEqual(scene.port.events({ modifiedSinceMs: Date.parse("2026-11-27T07:00:00Z") }), [BROKEN]);
      assert.deepEqual(scene.port.events({ modifiedSinceMs: Date.parse("2026-11-27T07:00:03Z") }), []);
    });

    test("the events of a read file are not filtered by time", () => {
      const scene = subject.open();
      scene.put("server.trace.ndjson", [BOOT, BROKEN], "2026-11-27T07:00:00Z");
      assert.deepEqual(scene.port.events({ modifiedSinceMs: Date.parse("2026-11-27T06:00:00Z") }), [BOOT, BROKEN]);
    });

    test("lines that are not events are ignored and the other files are still read", () => {
      const scene = subject.open();
      scene.putNoise("server.trace.ndjson");
      scene.put("server.trace.ndjson.1", [BOOT]);
      assert.deepEqual(scene.port.events(EVER), [BOOT]);
    });

    test("a file that cannot be read counts as empty and the others are still read", () => {
      const scene = subject.open();
      scene.putUnreadable("server.trace.ndjson.3");
      scene.put("server.trace.ndjson", [BOOT]);
      assert.deepEqual(scene.port.events(EVER), [BOOT]);
    });

    test("a log dir that cannot be listed has no events", () => {
      assert.deepEqual(subject.open().unlistable.events(EVER), []);
    });
  });
};
