// The rule behind "no test builds repo-ops on the machine's /tmp" fails on a bypass: kept as a test so it cannot rot into a no-op.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";

const T3_DIR = fileURLToPath(new URL("..", import.meta.url));
const messagesFor = async (filePath: string, code: string): Promise<ReadonlyArray<string>> => {
  const [result] = await new ESLint({ cwd: T3_DIR }).lintText(code, { filePath: `${T3_DIR}${filePath}` });
  return result!.messages.map((m) => m.message);
};

const WITHOUT = "declare const make: (c: object) => void;\ndeclare const createRepoOps: typeof make;\ncreateRepoOps({ policy: {} });";
const SPREAD = "declare const make: (c: object) => void;\ndeclare const createRepoOps: typeof make;\nconst more = {};\ncreateRepoOps({ policy: {}, ...more });";
const WITH = "declare const make: (c: object) => void;\ndeclare const createRepoOps: typeof make;\nconst tempDir = '/x';\ncreateRepoOps({ policy: {}, tempDir });";
const WITH_KEY = "declare const make: (c: object) => void;\ndeclare const createRepoOps: typeof make;\ncreateRepoOps({ policy: {}, tempDir: '/x' });";
const TEMP_DIR_RULE = /Pass `tempDir:/;

test("a test calling createRepoOps without tempDir fails lint", async () => {
  const messages = await messagesFor("tests/some.test.ts", WITHOUT);
  assert.ok(messages.some((m) => TEMP_DIR_RULE.test(m)), messages.join("\n"));
});

test("a tempDir that only a spread might carry does not count", async () => {
  const messages = await messagesFor("tests/some.test.ts", SPREAD);
  assert.ok(messages.some((m) => TEMP_DIR_RULE.test(m)), messages.join("\n"));
});

test("a test calling createRepoOps with tempDir passes lint", async () => {
  for (const code of [WITH, WITH_KEY]) {
    assert.deepEqual((await messagesFor("tests/fakes/some.ts", code)).filter((m) => TEMP_DIR_RULE.test(m)), []);
  }
});

test("the live scenes keep the real temp directory", async () => {
  assert.deepEqual((await messagesFor("tests/live/scenes.ts", WITHOUT)).filter((m) => TEMP_DIR_RULE.test(m)), []);
});
