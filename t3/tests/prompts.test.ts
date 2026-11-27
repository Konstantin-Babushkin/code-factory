import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (rel: string): string => readFileSync(new URL(rel, import.meta.url), "utf8");

test("every placeholder in acceptance.md is filled by the variables cf.ts passes", () => {
  // eslint-disable-next-line no-restricted-syntax -- debt prompts-test-reads-workflow-files
  const vars = new Set([...read("../workflows/prompts/acceptance.md").matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]));
  // eslint-disable-next-line no-restricted-syntax -- debt prompts-test-reads-workflow-files
  const call = /fill\(prompts\.acceptance, \{([^}]*)\}\)/.exec(read("../workflows/cf.ts"));
  assert.ok(call, "fill(prompts.acceptance, ...) not found in cf.ts");
  const passed = new Set([...call[1].matchAll(/(\w+)\s*(?::|,|$)/gm)].map((m) => m[1]));
  for (const v of vars) assert.ok(passed.has(v), `acceptance.md uses {{${v}}} but cf.ts does not pass it`);
  assert.ok(vars.has("baseRef"));
});

test("acceptance.md compares with origin/{{baseRef}} after a fetch, not the local main", () => {
  // eslint-disable-next-line no-restricted-syntax -- debt prompts-test-reads-workflow-files
  const md = read("../workflows/prompts/acceptance.md");
  assert.match(md, /git fetch origin \{\{baseRef\}\}/);
  assert.match(md, /origin\/\{\{baseRef\}\}/);
  assert.match(md, /never the local `main`/);
});

test("discuss.md asks for end-state criteria with a good and a bad example", () => {
  // eslint-disable-next-line no-restricted-syntax -- debt prompts-test-reads-workflow-files
  const md = read("../workflows/prompts/discuss.md");
  assert.match(md, /end state/);
  assert.match(md, /Good:/);
  assert.match(md, /Bad:/);
});
