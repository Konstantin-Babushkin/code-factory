// The live t3log scene over a real temp log dir: it checks the newest registration when the rotated files still hold one,
// and passes without one, since a skipped deploy logs no new event and the server log rotates it out.
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { createHost } from "../workflows/lib/ports/host.ts";
import { t3logScene, type LiveEnv } from "./live/scenes.ts";
import { loadFailure, registered, spanLine } from "./server-log-lines.ts";

const tmp = mkdtempSync(join(tmpdir(), "cf-t3log-scene-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const lines: string[] = [];
const env: LiveEnv = { configDir: "/cfg", t3Dir: "/t3", host: createHost(), now: () => 0, log: (line) => lines.push(line) };

const logDirWith = (files: Record<string, ReadonlyArray<string>>): string => {
  const dir = mkdtempSync(join(tmp, "logs-"));
  for (const [name, content] of Object.entries(files)) writeFileSync(join(dir, name), content.length === 0 ? "" : `${content.join("\n")}\n`);
  return dir;
};

test("rotated files without a registration event pass and say so", async () => {
  lines.length = 0;
  const dir = logDirWith({
    "server.trace.ndjson": [spanLine(loadFailure("2026-11-27T21:30:00Z", "old.ts", "gone"))],
    "server.trace.ndjson.1": ["not json", "{\"type\":\"effect-span\"}"],
    "server.trace.ndjson.2": [],
  });
  const scene = t3logScene(env, dir);
  assert.equal(await scene.skipReason(), null);
  await scene.run();
  assert.deepEqual(lines, ["t3log: no registration in window"]);
});

test("a log dir with no file in it passes without a registration", async () => {
  lines.length = 0;
  await t3logScene(env, logDirWith({})).run();
  assert.deepEqual(lines, ["t3log: no registration in window"]);
});

test("a registration in a rotated file is still checked: the newest one is reported", async () => {
  lines.length = 0;
  const dir = logDirWith({
    "server.trace.ndjson": [spanLine(registered("2026-11-27T21:22:00Z", ["cf@6", "cf-watch@1"]))],
    "server.trace.ndjson.1": [spanLine(registered("2026-11-27T20:00:00Z", ["cf@5"]))],
  });
  await t3logScene(env, dir).run();
  assert.deepEqual(lines, ["t3log: 2 registrations, newest lists cf@6 cf-watch@1"]);
});

test("a registration whose workflow names are not name@version fails the scene", async () => {
  const dir = logDirWith({ "server.trace.ndjson": [spanLine(registered("2026-11-27T21:22:00Z", ["not a name"]))] });
  await assert.rejects(t3logScene(env, dir).run(), /workflow names of the newest registration/);
});

test("a registration that lists no workflow fails the scene", async () => {
  const dir = logDirWith({ "server.trace.ndjson": [spanLine(registered("2026-11-27T21:22:00Z", []))] });
  await assert.rejects(t3logScene(env, dir).run(), /workflow names of the newest registration/);
});

test("a log dir that does not exist skips the scene", async () => {
  const dir = join(tmp, "no-such-dir");
  assert.equal(await t3logScene(env, dir).skipReason(), `no T3 log dir at ${dir}`);
});
