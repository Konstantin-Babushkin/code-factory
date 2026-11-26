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

test("the example repo config has both spend limits off", () => {
  const cfg = JSON.parse(readFileSync(new URL("../workflows/config.example/repos/example.json", import.meta.url), "utf8"));
  assert.deepEqual(cfg.budgetUsd, { perTask: null, perDay: null });
});

test("cf.ts imports lib/spend.ts dynamically and adds the budget step only on cf@3 with a limit", () => {
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.match(src, /await import\(`\.\/lib\/spend\.ts\?v=/);
  assert.match(src, /const budget = isV3 \? budgetSettings\(cfg\) : null;/);
  assert.match(src, /budget: budget !== null && isBudgetOn\(budget\) \? budget : null/);
  assert.match(src, /if \(who\.budget !== null\) \{\n\s+const b = yield\* step\(`\$\{n\}\/budget\?`/);
});

test("cf.ts: the YOLO merge is a try step, the old yolo-merge step is not called, the conflict round has its own cycle range", () => {
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.match(src, /step\.try\(`yolo-merge-\$\{k\}`/);
  assert.doesNotMatch(src, /step\("yolo-merge"/);
  assert.match(src, /cycle\(ctx, thread, done\.handoff, 20000 \+ k\)/);
  assert.match(src, /cycle\(ctx, thread, fixed\.value as HandoffT, 10000 \+ k\)/);
  assert.doesNotMatch(src, /\["-lc",/);
});
