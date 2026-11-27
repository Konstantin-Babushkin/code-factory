// The rules behind "docker is spawned only by lib/ports/runtime.ts" and "only t3/tests/live/ builds the real docker runner"
// fail on a bypass: the deliberate failure kept as a test so the rules cannot rot into no-ops. Why they exist: T-0168, a Stryker
// mutant of liveDirName deleted /tmp; a mutant of the ownership rule must never be able to reach somebody else's containers.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";

const T3_DIR = fileURLToPath(new URL("..", import.meta.url));
const messagesFor = async (filePath: string, code: string): Promise<ReadonlyArray<string>> => {
  const [result] = await new ESLint({ cwd: T3_DIR }).lintText(code, { filePath: `${T3_DIR}${filePath}` });
  return result!.messages.map((m) => m.message);
};

const SPAWN_RULE = /Spawn docker only through lib\/ports\/runtime\.ts/;
const RUNNER_RULE = /Only t3\/tests\/live\/ may use the real docker runner/;
const SPAWN = 'import { execFile } from "node:child_process";\nexecFile("docker", ["ps"], () => {});';

const SPAWNERS: ReadonlyArray<[string, string]> = [
  ["the pipeline", "workflows/lib/pipeline.ts"],
  ["repo-ops", "workflows/lib/repo-ops.ts"],
  ["another port", "workflows/lib/ports/git.ts"],
  ["the GitHub port", "workflows/lib/ports/github.ts"],
  ["cf.ts", "workflows/cf.ts"],
  ["cf-watch.ts", "workflows/cf-watch.ts"],
  ["a contract test", "tests/contract/runtime.contract.ts"],
  ["a unit test", "tests/some.test.ts"],
  ["a fake", "tests/fakes/docker.ts"],
  ["a live scene", "tests/live/scenes.ts"],
];

for (const [where, file] of SPAWNERS) {
  test(`a docker command spawned from ${where} fails lint`, async () => {
    const messages = await messagesFor(file, SPAWN);
    assert.ok(messages.some((m) => SPAWN_RULE.test(m)), messages.join("\n"));
  });
}

test("the runtime adapter itself may spawn docker", async () => {
  const messages = await messagesFor("workflows/lib/ports/runtime.ts", SPAWN);
  assert.deepEqual(messages.filter((m) => SPAWN_RULE.test(m)), []);
});

const REAL_RUNNER = 'import { execDocker } from "../workflows/lib/ports/runtime.ts";\nexport const run = execDocker;';
const NAMESPACE_RUNNER = 'import * as runtime from "../workflows/lib/ports/runtime.ts";\nexport const run = runtime.execDocker;\nexport const other = runtime["execDocker"];';

test("a test outside tests/live/ that builds the real docker runner fails lint, by import or by namespace", async () => {
  for (const file of ["tests/some.test.ts", "tests/contract/runtime.contract.ts", "tests/fakes/docker.ts"]) {
    for (const code of [REAL_RUNNER, NAMESPACE_RUNNER]) {
      const messages = await messagesFor(file, code);
      assert.ok(messages.some((m) => RUNNER_RULE.test(m)), `${file}\n${messages.join("\n")}`);
    }
  }
});

test("a live scene and the recorder under tests/live/ may use the real docker runner", async () => {
  for (const file of ["tests/live/scenes.ts", "tests/live/record.ts"]) {
    const messages = await messagesFor(file, REAL_RUNNER.replace("../workflows", "../../workflows"));
    assert.deepEqual(messages.filter((m) => RUNNER_RULE.test(m)), [], file);
  }
});

test("a test may inject a runner of its own", async () => {
  const code = 'import type { DockerRunner } from "../workflows/lib/ports/runtime.ts";\nexport const runner: DockerRunner = async () => ({ exitCode: 0, stdout: "", stderr: "", isTimedOut: false, spawnError: null });';
  const messages = await messagesFor("tests/some.test.ts", code);
  assert.deepEqual(messages.filter((m) => RUNNER_RULE.test(m) || SPAWN_RULE.test(m)), []);
});
