// The pure parts of `make contract.record`: the recordings manifest, the Dockerfile pins, the transcript reduction.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { installedGhVersion, parseManifest, pinOf, reduceTranscriptLine, splitArgs } from "./live/record.ts";

test("a gh command line splits on spaces, and a double-quoted argument stays one", () => {
  assert.deepEqual(splitArgs('pr list --search "Revert in:title" --limit 30'), ["pr", "list", "--search", "Revert in:title", "--limit", "30"]);
});

test("the manifest has a name, a mode and the gh arguments per line; comments and blank lines are skipped", () => {
  assert.deepEqual(parseManifest("# c\n\nview-a\tjson\tpr view 1 --json url\nview-b\tfail\tpr view 2\n"), [
    { name: "view-a", mode: "json", args: ["pr", "view", "1", "--json", "url"] },
    { name: "view-b", mode: "fail", args: ["pr", "view", "2"] },
  ]);
  for (const bad of ["only-name", "n\tmaybe\targs", "n\tjson\t"]) assert.throws(() => parseManifest(bad), /bad recordings line/);
});

test("the committed manifest parses and names each recording once", () => {
  const rows = parseManifest(readFileSync(new URL("./fixtures/gh/recordings.tsv", import.meta.url), "utf8"));
  assert.ok(rows.length >= 10);
  assert.equal(new Set(rows.map((r) => r.name)).size, rows.length);
  assert.ok(rows.every((r) => r.args[0] === "pr" || r.args[0] === "api"));
});

test("a pin is read from the Dockerfile ARG; a missing one is an error", () => {
  assert.equal(pinOf("FROM x\nARG T3_VERSION=0.1.12\nARG OTHER=1\n", "T3_VERSION"), "0.1.12");
  assert.throws(() => pinOf("FROM x\n", "T3_VERSION"), /no T3_VERSION/);
});

test("a transcript line is reduced to the fields the usage parser reads; other lines are dropped", () => {
  const assistant = JSON.stringify({ type: "assistant", timestamp: "t", cwd: "/secret", message: { id: "m", model: "x", content: "secret text", usage: { input_tokens: 1 } } });
  assert.equal(reduceTranscriptLine(assistant), JSON.stringify({ type: "assistant", timestamp: "t", message: { id: "m", model: "x", usage: { input_tokens: 1 } } }));
  assert.equal(reduceTranscriptLine(JSON.stringify({ type: "user", timestamp: "t", message: { content: "secret" } })), JSON.stringify({ type: "user", timestamp: "t" }));
  assert.equal(reduceTranscriptLine(JSON.stringify({ type: "assistant", timestamp: "t", message: { id: "m" } })), null);
  assert.equal(reduceTranscriptLine("not json"), null);
});

test("gh is recorded only when the installed version is the Dockerfile pin", () => {
  assert.equal(installedGhVersion("gh version 2.106.0 (2026-11-25)\nhttps://github.com/cli/cli/releases/tag/v2.106.0\n", "2.106.0"), "2.106.0");
  assert.throws(() => installedGhVersion("gh version 2.107.0 (2026-12-01)\n", "2.106.0"), /gh on this host is 2.107.0, the Dockerfile pins 2.106.0/);
  assert.throws(() => installedGhVersion("not gh\n", "2.106.0"), /cannot read the gh version/);
});
