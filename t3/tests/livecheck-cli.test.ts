// live-check's decisions through their real entry: a node process on a temp log dir, as live-check.sh runs it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs";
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

const NO_RECORD = join(tmp, "no-such-record");
const evidence = (dir: string, since: string, hash: string, recordFile = NO_RECORD): string =>
  livecheck("evidence", dir, since, hash, recordFile);

test("`evidence` prints the source, the time of the newest registration and its workflows, one per line", () => {
  assert.equal(evidence(logDir, "0", "h"), `event\n${RELOAD}\ncf@6\ncf-watch@1\ncf-debt@1\n`);
});

test("`evidence` after a time prints only a registration since, else `none` and that a reload is expected", () => {
  assert.equal(evidence(logDir, String(RELOAD), "h"), `event\n${RELOAD}\ncf@6\ncf-watch@1\ncf-debt@1\n`);
  assert.equal(evidence(logDir, String(RELOAD + 1), "h"), "none\nreload-expected\n");
});

test("`evidence` finds a registration in an older rotated file", () => {
  const dir = mkdtempSync(join(tmp, "older-"));
  writeFileSync(join(dir, "server.trace.ndjson.4"), spanLine(registered("2026-11-27T05:00:00Z", ["cf@6"])));
  writeFileSync(join(dir, "server.trace.ndjson"), "other output\n");
  assert.equal(evidence(dir, "0", "h"), `event\n${BOOT}\ncf@6\n`);
});

const emptyLogDir = (): string => mkdtempSync(join(tmp, "rotated-"));

test("`save-record` writes the record that `evidence` then uses when the log holds no event", () => {
  const file = join(tmp, "REGISTERED");
  livecheck("save-record", file, "h1", String(BOOT), "cf@6\ncf-watch@1");
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), { workflows_hash: "h1", at_ms: BOOT, workflows: ["cf@6", "cf-watch@1"] });
  assert.equal(evidence(emptyLogDir(), "0", "h1", file), `record\n${BOOT}\ncf@6\ncf-watch@1\n`);
  assert.equal(evidence(emptyLogDir(), "0", "h2", file), "none\nother-hash\n");
  assert.equal(evidence(emptyLogDir(), String(BOOT), "h1", file), "none\nreload-expected\n");
  assert.equal(evidence(logDir, "0", "h2", file), `event\n${RELOAD}\ncf@6\ncf-watch@1\ncf-debt@1\n`);
});

test("`save-record` twice leaves the same file and no temp file", () => {
  const dir = mkdtempSync(join(tmp, "saved-"));
  const file = join(dir, "REGISTERED");
  livecheck("save-record", file, "h1", "5", "cf@6");
  const first = readFileSync(file, "utf8");
  livecheck("save-record", file, "h1", "5", "cf@6");
  assert.equal(readFileSync(file, "utf8"), first);
  assert.deepEqual(readdirSync(dir), ["REGISTERED"]);
});

test("`evidence` says `no-record` for a missing record file and `unreadable-record` for one that is not a record", () => {
  assert.equal(evidence(emptyLogDir(), "0", "h"), "none\nno-record\n");
  const broken = join(tmp, "broken-record");
  writeFileSync(broken, "not json");
  assert.equal(evidence(emptyLogDir(), "0", "h", broken), "none\nunreadable-record\n");
  assert.equal(existsSync(broken), true);
});

test("`load-failures` prints `file: reason` of each failure since the time", () => {
  assert.equal(livecheck("load-failures", logDir, String(RELOAD)), "cf-broken.ts: SyntaxError: bad\n");
  assert.equal(livecheck("load-failures", logDir, String(RELOAD + 11 * 60_000)), "\n");
});

test("a log dir that does not exist has no registration (and so no evidence) and no failure", () => {
  const missing = join(tmp, "no-such-dir");
  assert.equal(evidence(missing, "0", "h"), "none\nno-record\n");
  assert.equal(livecheck("load-failures", missing, "0"), "\n");
});
