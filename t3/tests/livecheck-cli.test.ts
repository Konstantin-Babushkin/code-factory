// live-check's decisions through their real entry: a node process on a temp log dir, as live-check.sh runs it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { loadFailure, registered, spanLine } from "./server-log-lines.ts";

// Spawned, never read: the entry is run as a program, which is what this test is about.
const ENTRY = join(import.meta.dirname, "..", "workflows", "lib", "livecheck-cli.ts");

const tmp = mkdtempSync(join(tmpdir(), "cf-livecheck-cli-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const logDir = mkdtempSync(join(tmp, "logs-"));
const put = (file: string, modified: string, ...lines: string[]): void => {
  writeFileSync(join(logDir, file), `${lines.join("\n")}\n`);
  utimesSync(join(logDir, file), new Date(modified), new Date(modified));
};
const BOOT = Date.parse("2026-11-27T05:00:00Z");
const RELOAD = Date.parse("2026-11-27T06:00:00Z");
put("server.trace.ndjson.1", "2026-11-27T05:30:00Z", spanLine(registered("2026-11-27T05:00:00Z", ["cf@6", "cf-watch@1"])));
put("server.trace.ndjson", "2026-11-27T06:30:00Z",
  spanLine(registered("2026-11-27T06:00:00Z", ["cf@6", "cf-watch@1", "cf-debt@1"])),
  spanLine(loadFailure("2026-11-27T06:10:00Z", "cf-broken.ts", "SyntaxError: bad")));

const livecheck = (...args: string[]): string => {
  const run = spawnSync("node", [ENTRY, ...args], { encoding: "utf8" });
  assert.equal(run.status, 0, run.stderr);
  return run.stdout;
};

test("`registered` prints the time of the newest registration and its workflows, one per line", () => {
  assert.equal(livecheck("registered", logDir, "0"), `${RELOAD}\ncf@6\ncf-watch@1\ncf-debt@1\n`);
});

test("`registered` after a time prints only a registration since, and nothing when there is none", () => {
  assert.equal(livecheck("registered", logDir, String(RELOAD)), `${RELOAD}\ncf@6\ncf-watch@1\ncf-debt@1\n`);
  assert.equal(livecheck("registered", logDir, String(RELOAD + 1)), "");
});

test("`registered` finds a registration in an older rotated file", () => {
  const dir = mkdtempSync(join(tmp, "older-"));
  writeFileSync(join(dir, "server.trace.ndjson.4"), spanLine(registered("2026-11-27T05:00:00Z", ["cf@6"])));
  writeFileSync(join(dir, "server.trace.ndjson"), "other output\n");
  assert.equal(livecheck("registered", dir, "0"), `${BOOT}\ncf@6\n`);
});

test("`load-failures` prints `file: reason` of each failure since the time", () => {
  assert.equal(livecheck("load-failures", logDir, String(RELOAD)), "cf-broken.ts: SyntaxError: bad\n");
  assert.equal(livecheck("load-failures", logDir, String(RELOAD + 11 * 60_000)), "\n");
});

test("a log dir that does not exist has no registration and no failure", () => {
  const missing = join(tmp, "no-such-dir");
  assert.equal(livecheck("registered", missing, "0"), "");
  assert.equal(livecheck("load-failures", missing, "0"), "\n");
});
