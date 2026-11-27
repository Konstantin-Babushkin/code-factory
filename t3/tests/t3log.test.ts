// The T3 server log port on the fake and on a real temp dir, the parser's cases, and the recorded log lines of the pinned T3.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import { createT3Log, parseLogEvents } from "../workflows/lib/ports/t3log.ts";
import { t3LogContract, type T3LogScene } from "./contract/t3log.contract.ts";
import { FakeT3Log } from "./fakes/t3log.ts";
import { loadFailure, registered, spanLine } from "./server-log-lines.ts";

const FIXTURES = new URL("./fixtures/t3/0.1.12/", import.meta.url);
const fixture = (name: string): string => readFileSync(new URL(name, FIXTURES), "utf8");

t3LogContract({ name: "fake", open: () => new FakeT3Log() });

const tmp = mkdtempSync(join(tmpdir(), "cf-t3log-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const logs: string[] = [];
const openReal = (): T3LogScene => {
  const dir = mkdtempSync(join(tmp, "logs-"));
  const notADir = join(dir, "a-file");
  writeFileSync(notADir, "");
  return {
    port: createT3Log({ dir, log: (line) => logs.push(line) }),
    put: (file, events, modified) => {
      writeFileSync(join(dir, file), `${events.map((e) => spanLine(e)).join("\n")}\n`);
      if (modified) utimesSync(join(dir, file), new Date(modified), new Date(modified));
    },
    putNoise: (file) =>
      writeFileSync(join(dir, file), ["not json Workflows registered", "{\"type\":\"effect-span\"", spanLine(registered("2026-11-27T05:00:00Z", ["x@1"])).slice(0, 80), "other output"].join("\n")),
    putUnreadable: (file) => mkdirSync(join(dir, file)),
    unlistable: createT3Log({ dir: notADir, log: (line) => logs.push(line) }),
  };
};
t3LogContract({ name: "real, on a temp dir", open: openReal });

test("a log dir that cannot be listed is logged, with the dir", () => {
  logs.length = 0;
  const dir = join(tmp, "no-such-dir");
  createT3Log({ dir, log: (line) => logs.push(line) }).events({ modifiedSinceMs: 0 });
  assert.deepEqual(logs, [`t3log: cannot list ${dir}; no events`]);
});

const at = (iso: string): string => `${BigInt(Date.parse(iso)) * 1_000_000n}`;
const logged = (args: unknown, iso: string = "2026-11-27T10:00:00Z", extra: Record<string, unknown> = {}) =>
  ({ name: JSON.stringify(args, null, 2), timeUnixNano: at(iso), ...extra });
const span = (...events: unknown[]): string => JSON.stringify({ type: "effect-span", events });
const REG = ["Workflows registered", { directory: "/w", workflows: ["cf@6", "cf-watch@1"] }];
const FAILED = ["A workflow definitions file was not loaded", { message: "SyntaxError: bad\n  at x", file: "cf.ts", line: 3 }];

describe("parseLogEvents", () => {
  test("a registration lists its workflows, a load failure its file and the first line of its message", () => {
    assert.deepEqual(parseLogEvents([span(logged(REG)), span(logged(FAILED, "2026-11-27T10:06:00Z"))].join("\n")), [
      registered("2026-11-27T10:00:00Z", ["cf@6", "cf-watch@1"]),
      loadFailure("2026-11-27T10:06:00Z", "cf.ts", "SyntaxError: bad"),
    ]);
  });

  test("one span can carry several events, of which only the registrations and load failures count", () => {
    const events = parseLogEvents(span(logged(REG), logged(["something else"]), logged(FAILED, "2026-11-27T10:06:00Z")));
    assert.deepEqual(events.map((e) => e.kind), ["registered", "loadFailure"]);
  });

  test("a message that only starts like a registration is not one", () => {
    assert.deepEqual(parseLogEvents(span(logged(["Workflows registered later", { workflows: ["x@1"] }]))), []);
  });

  test("a load failure message is matched by what it says, not by its exact text", () => {
    const events = parseLogEvents(span(logged(["Warning: a workflow definitions file was not loaded!", { message: "m", file: "f.ts" }])));
    assert.deepEqual(events, [loadFailure("2026-11-27T10:00:00Z", "f.ts", "m")]);
  });

  test("a load failure without a file or a message still is one", () => {
    assert.deepEqual(parseLogEvents(span(logged([FAILED[0], {}]))), [loadFailure("2026-11-27T10:00:00Z", "(unknown file)", "")]);
    assert.deepEqual(parseLogEvents(span(logged([FAILED[0]]))), [loadFailure("2026-11-27T10:00:00Z", "(unknown file)", "")]);
  });

  test("a registration without a workflow list has none; entries that are not names are dropped", () => {
    assert.deepEqual(parseLogEvents(span(logged(["Workflows registered"]))), [registered("2026-11-27T10:00:00Z", [])]);
    assert.deepEqual(parseLogEvents(span(logged(["Workflows registered", { workflows: ["a@1", 2, null] }]))), [registered("2026-11-27T10:00:00Z", ["a@1"])]);
  });

  test("an event without a usable time stamp is dropped", () => {
    const base = { name: JSON.stringify(REG) };
    for (const stamp of [undefined, 1, "", "1.5", "abc", null]) assert.deepEqual(parseLogEvents(span({ ...base, timeUnixNano: stamp })), [], String(stamp));
  });

  test("an event whose name is not a JSON list, or not a string, is dropped", () => {
    const stamp = at("2026-11-27T10:00:00Z");
    for (const name of ["Workflows registered", "{}", "\"Workflows registered\"", 5, null]) {
      assert.deepEqual(parseLogEvents(span({ name, timeUnixNano: stamp })), [], String(name));
    }
  });

  test("the time is whole milliseconds even where nanoseconds do not fit a double", () => {
    const [event] = parseLogEvents(span({ name: JSON.stringify(REG), timeUnixNano: "1795759882754871416" }));
    assert.equal(event!.atMs, 1795759882754);
  });

  test("lines that are not log spans are ignored", () => {
    const text = ["", "not json Workflows registered", span(), JSON.stringify({ type: "effect-span", events: "Workflows registered" }),
      JSON.stringify([REG]), JSON.stringify({ type: "effect-span" }), span(logged(REG))].join("\n");
    assert.equal(parseLogEvents(text).length, 1);
    assert.deepEqual(parseLogEvents(""), []);
  });
});

describe("recorded log lines of the pinned T3", () => {
  test("the real `Workflows registered` line lists the workflows the factory loaded", () => {
    assert.deepEqual(parseLogEvents(fixture("server-registered.ndjson")), [
      registered(new Date(1795759882754).toISOString(), ["cf-watch@1", "cf@5", "cf@6", "cf-debt@1"]),
    ]);
  });

  test("a load failure line of the recorded shape comes back typed", () => {
    assert.deepEqual(parseLogEvents(fixture("server-load-failure.ndjson")), [
      loadFailure(new Date(1795762000123).toISOString(), "cf-broken.ts", "SyntaxError: Unexpected token '}'"),
    ]);
  });

  test("a recorded log in a dir is read through the adapter", () => {
    const dir = mkdtempSync(join(tmp, "recorded-"));
    writeFileSync(join(dir, "server.trace.ndjson"), fixture("server-registered.ndjson"));
    writeFileSync(join(dir, "server.trace.ndjson.1"), fixture("server-load-failure.ndjson"));
    const events = createT3Log({ dir }).events({ modifiedSinceMs: 0 });
    assert.deepEqual(events.map((e) => e.kind), ["registered", "loadFailure"]);
  });
});
