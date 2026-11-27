import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

test("cf.ts imports lib/ dynamically, never statically (T3 module cache)", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.doesNotMatch(src, /from\s+["']\.\/lib\//);
  assert.match(src, /await import\(`\.\/lib\/policy\.ts\?v=/);
});

test("the top-level workflow files register exactly cf@4, cf-watch@1 and cf-debt@1", async () => {
  const { workflowVersions } = await import("../workflows/lib/livecheck.ts");
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const dir = new URL("../workflows/", import.meta.url);
  const sources = readdirSync(dir).filter((f) => f.endsWith(".ts")).sort().map((f) => readFileSync(new URL(f, dir), "utf8"));
  assert.deepEqual(workflowVersions(sources.join("\n")), ["cf-debt@1", "cf-watch@1", "cf@4"]);
  assert.equal(sources.length, 2);
});

test("the example repo config sets yolo off and no post-merge command", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const cfg = JSON.parse(readFileSync(new URL("../workflows/config.example/repos/example.json", import.meta.url), "utf8"));
  assert.equal(cfg.yolo, false);
  assert.equal(cfg.postMerge.command, null);
});

test("the example repo config has both spend limits off", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const cfg = JSON.parse(readFileSync(new URL("../workflows/config.example/repos/example.json", import.meta.url), "utf8"));
  assert.deepEqual(cfg.budgetUsd, { perTask: null, perDay: null });
});

test("cf.ts imports lib/spend.ts dynamically and adds the budget step only on cf@3 with a limit", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.match(src, /await import\(`\.\/lib\/spend\.ts\?v=/);
  assert.match(src, /const budget = isV3 \? budgetSettings\(cfg\) : null;/);
  assert.match(src, /budget: budget !== null && isBudgetOn\(budget\) \? budget : null/);
  assert.match(src, /if \(who\.budget !== null\) \{\n\s+const b = yield\* step\(`\$\{n\}\/budget\?`/);
});

test("cf.ts: the YOLO merge is a try step, the old yolo-merge step is not called, the conflict round has its own cycle range", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.match(src, /step\.try\(`yolo-merge-\$\{k\}`/);
  assert.doesNotMatch(src, /step\("yolo-merge"/);
  assert.match(src, /cycle\(ctx, thread, done\.handoff, 20000 \+ k\)/);
  assert.match(src, /cycle\(ctx, thread, fixed\.value as HandoffT, 10000 \+ k\)/);
  assert.doesNotMatch(src, /\["-lc",/);
});

test("cf.ts: only the cf@4 definition waits on cf-pause; the sized-sleep branch keeps its step names (L57)", () => {
  // eslint-disable-next-line no-restricted-syntax -- task 3 (cf-ports) deletes or rewrites this test
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.match(src, /isPauseWakeable: version === 4/);
  assert.match(src, /if \(who\.isPauseWakeable\) yield\* awaitPauseEnd\(n\);\n\s+else \{\n\s+const pausedFor = yield\* step\(`\$\{n\}\/pause\?`/);
  assert.match(src, /yield\* sleep\(`\$\{n\}\/paused`, `\$\{pausedFor\} minutes`\)/);
  assert.match(src, /step\(`\$\{n\}\/pause-check-\$\{i\}`/);
  assert.match(src, /wait\(`\$\{n\}\/pause-wait-\$\{i\}`, \{\n\s+channel: "cf-pause"/);
  assert.match(src, /const cf = workflow\("cf", \{ version: 4, .*cfBodyFor\(4\)\);/);
});
