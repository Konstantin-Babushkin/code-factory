// `cf spend`'s backend through its real entry: a node process on a temp transcript dir and config dir.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

// Spawned, never read: the entry is run as a program, which is what this test is about.
const ENTRY = join(import.meta.dirname, "..", "workflows", "lib", "spend-cli.ts");

const tmp = mkdtempSync(join(tmpdir(), "cf-spend-cli-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const message = (id: string, model: string, output: number, timestamp: string): string =>
  JSON.stringify({ type: "assistant", timestamp, message: { id, model, usage: { input_tokens: 0, output_tokens: output } } });

const projects = join(tmp, "projects");
const put = (dir: string, lines: ReadonlyArray<string>): void => {
  mkdirSync(join(projects, dir), { recursive: true });
  writeFileSync(join(projects, dir, "s.jsonl"), lines.join("\n"));
};
const now = new Date().toISOString();
put("-w-code-factory-cf-T-0108-x-aaaa", [message("a", "claude-opus-5-5", 1e6, now), message("a", "claude-opus-5-5", 1e6, now)]);
put("-w-code-factory-cf-T-0109-x-bbbb", [message("b", "claude-sonnet-5-5", 1e6, now)]);
put("-factory-repos-code-factory", [message("c", "claude-opus-5-5", 1e6, now)]);

const config = join(tmp, "config");
mkdirSync(config);
writeFileSync(join(config, "alerts.json"), JSON.stringify({ timezone: "UTC" }));

const run = (args: ReadonlyArray<string>) =>
  spawnSync(process.execPath, [ENTRY, ...args], {
    encoding: "utf8",
    env: { ...process.env, CF_CLAUDE_PROJECTS: projects },
  });

test("prints the named tasks' spend, today's spend of every cf task and the time zone as JSON", () => {
  const result = run([config, "T-0108", "T-0999"]);
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(JSON.parse(result.stdout), {
    tasks: { "T-0108": 20, "T-0999": 0 }, // one message listed twice counts once; opus output is $20 per 1M
    dayUsd: 30, // T-0108's $20 and T-0109's sonnet $10; the non-cf dir does not count
    unknownModels: [],
    timeZone: "UTC",
  });
});

test("without a config dir it exits 2 and prints the usage", () => {
  const result = run([]);
  assert.equal(result.status, 2);
  assert.equal(result.stdout, "");
  assert.match(result.stderr, /^usage: spend-cli\.ts <config dir> \[T-NNNN \.\.\.\]/);
});
