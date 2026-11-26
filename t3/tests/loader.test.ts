import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("cf.ts imports lib/ dynamically, never statically (T3 module cache)", () => {
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.doesNotMatch(src, /from\s+["']\.\/lib\//);
  assert.match(src, /await import\(`\.\/lib\/policy\.ts\?v=/);
});

test("cf.ts registers cf@2 (live runs) and cf@3, cf-watch and cf-debt stay at 1", async () => {
  const { workflowVersions } = await import("../workflows/lib/policy.ts");
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.deepEqual(workflowVersions(src), ["cf-debt@1", "cf-watch@1", "cf@2", "cf@3"]);
});

test("the example repo config sets yolo off and no post-merge command", () => {
  const cfg = JSON.parse(readFileSync(new URL("../workflows/config.example/repos/example.json", import.meta.url), "utf8"));
  assert.equal(cfg.yolo, false);
  assert.equal(cfg.postMerge.command, null);
});
