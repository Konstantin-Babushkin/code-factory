// The rule behind "git is spawned only by lib/ports/git.ts" (cf-ports rule 1) fails on a bypass: the deliberate
// failure the task asks to show, kept as a test so the rule cannot rot into a no-op.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";

const T3_DIR = fileURLToPath(new URL("..", import.meta.url));
const messagesFor = async (filePath: string, code: string): Promise<ReadonlyArray<string>> => {
  const [result] = await new ESLint({ cwd: T3_DIR }).lintText(code, { filePath: `${T3_DIR}${filePath}` });
  return result!.messages.map((m) => m.message);
};

const BYPASSES: ReadonlyArray<[string, string, string]> = [
  ["the pipeline", "workflows/lib/pipeline.ts", 'export const sneak = (run: (c: string) => void) => run("git");'],
  ["repo-ops", "workflows/lib/repo-ops.ts", 'export const sneak = (exec: (c: string, a: string[]) => void) => exec("git", ["status"]);'],
  ["cf.ts", "workflows/cf.ts", 'import { execFile } from "node:child_process";\nexecFile("git", ["status"], () => {});'],
  ["cf-watch.ts", "workflows/cf-watch.ts", 'export const sneak = (run: (c: string) => void) => run("git");'],
];

for (const [where, file, code] of BYPASSES) {
  test(`a git command spawned from ${where} fails lint`, async () => {
    const messages = await messagesFor(file, code);
    assert.ok(messages.some((m) => /Spawn git only through lib\/ports\/git\.ts/.test(m)), messages.join("\n"));
  });
}

test("the git adapter itself may spawn git", async () => {
  const messages = await messagesFor("workflows/lib/ports/git.ts", 'import { execFile } from "node:child_process";\nexecFile("git", ["status"], () => {});');
  assert.deepEqual(messages.filter((m) => /Spawn git only/.test(m)), []);
});
