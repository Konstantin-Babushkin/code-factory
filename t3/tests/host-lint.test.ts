// The rules behind "only the host port touches files, the OS and the environment" (cf-ports rule 1, task 10) fail on a
// bypass: the deliberate failure the task asks to show, kept as a test so the rules cannot rot into no-ops.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";

const T3_DIR = fileURLToPath(new URL("..", import.meta.url));
const messagesFor = async (filePath: string, code: string): Promise<ReadonlyArray<string>> => {
  const [result] = await new ESLint({ cwd: T3_DIR }).lintText(code, { filePath: `${T3_DIR}${filePath}` });
  return result!.messages.map((m) => m.message);
};

const READ_ENV = "export const path = process.env.PATH;";
const READ_FILE = 'import { readFileSync } from "node:fs";\nexport const text = readFileSync("/x", "utf8");';
const WHERE_PROCESS: ReadonlyArray<[string, string]> = [
  ["lib/policy.ts", "workflows/lib/policy.ts"],
  ["repo-ops", "workflows/lib/repo-ops.ts"],
  ["cf.ts", "workflows/cf.ts"],
  ["cf-watch.ts", "workflows/cf-watch.ts"],
  ["cf-watcher.ts", "workflows/cf-watcher.ts"],
  ["cf-tg.ts", "workflows/cf-tg.ts"],
  ["cf-pr-sync.ts", "workflows/cf-pr-sync.ts"],
  ["cf-merge-batch.ts", "workflows/cf-merge-batch.ts"],
];
for (const [where, file] of WHERE_PROCESS) {
  test(`reading process from ${where} fails lint`, async () => {
    const messages = await messagesFor(file, READ_ENV);
    assert.ok(messages.some((m) => /process is read only in lib\/ports/.test(m)), messages.join("\n"));
  });
}

const WHERE_FS: ReadonlyArray<[string, string]> = [
  ["repo-ops", "workflows/lib/repo-ops.ts"],
  ["spend.ts", "workflows/lib/spend.ts"],
  ["livecheck-cli.ts", "workflows/lib/livecheck-cli.ts"],
  ["cf.ts", "workflows/cf.ts"],
  ["cf-watch.ts", "workflows/cf-watch.ts"],
  ["cf-watcher.ts", "workflows/cf-watcher.ts"],
  ["cf-tg.ts", "workflows/cf-tg.ts"],
  ["cf-pr-sync.ts", "workflows/cf-pr-sync.ts"],
  ["cf-merge-batch.ts", "workflows/cf-merge-batch.ts"],
];
for (const [where, file] of WHERE_FS) {
  test(`importing node:fs from ${where} fails lint`, async () => {
    const messages = await messagesFor(file, READ_FILE);
    assert.ok(messages.some((m) => /host\.ts|statSync/.test(m)), messages.join("\n"));
  });
}

test("the workflow files may still stat a file for the mtime of a dynamic import", async () => {
  const messages = await messagesFor("workflows/cf.ts", 'import { statSync } from "node:fs";\nexport const at = statSync("/x").mtimeMs;');
  assert.deepEqual(messages, []);
});

test("the workflow files may not import node:os", async () => {
  const messages = await messagesFor("workflows/cf-watch.ts", 'import { homedir } from "node:os";\nexport const home = homedir();');
  assert.ok(messages.some((m) => /host\.ts/.test(m)), messages.join("\n"));
});

test("the host adapter and the CLI entries may touch what they own", async () => {
  assert.deepEqual(await messagesFor("workflows/lib/ports/host.ts", `${READ_FILE}\n${READ_ENV.replace("export const path", "export const hostPath")}`), []);
  assert.deepEqual(await messagesFor("workflows/lib/spend-cli.ts", "export const args = process.argv;"), []);
});
