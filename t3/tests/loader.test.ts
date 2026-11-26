import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("cf.ts imports lib/ dynamically, never statically (T3 module cache)", () => {
  const src = readFileSync(new URL("../workflows/cf.ts", import.meta.url), "utf8");
  assert.doesNotMatch(src, /from\s+["']\.\/lib\//);
  assert.match(src, /await import\(`\.\/lib\/policy\.ts\?v=/);
});
