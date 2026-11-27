// The git adapter on real repos: the shared contract, plus what only the real one does (it logs every failure).
import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import { createGitPort } from "../workflows/lib/ports/git.ts";
import { removeTempDirs } from "./fakes/temp-dirs.ts";
import { defineGitContract } from "./contract/git.contract.ts";
import { openRealScene, useIsolatedGitEnv, type RealGitLog } from "./contract/git-real-scene.ts";

let restoreEnv = (): void => {};
before(() => {
  restoreEnv = useIsolatedGitEnv();
});
after(() => restoreEnv());
after(removeTempDirs);

const log: RealGitLog = { lines: [] };
defineGitContract(openRealScene(log));

test("a failing git command is logged with the command, the exit code and the first line of stderr", async () => {
  const lines: string[] = [];
  const port = createGitPort({ log: (line) => lines.push(line) });
  const result = await port.fetchBase("/this/directory/does/not/exist", "main");
  assert.equal(result.ok, false);
  assert.equal(lines.length, 1);
  assert.match(lines[0]!, /^git fetch origin main \(in \/this\/directory\/does\/not\/exist\) exit 1: .*ENOENT/);
});

test("a command that succeeds logs nothing", async () => {
  const lines: string[] = [];
  const port = createGitPort({ log: (line) => lines.push(line) });
  await port.workingTree(process.cwd());
  assert.deepEqual(lines, []);
});
