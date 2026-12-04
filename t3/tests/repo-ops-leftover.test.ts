// T-0104: the post-merge command (`live`) and the red check remove and make their worktree again before they run the
// command, so the group an interrupted attempt left behind must be found without anything inside that worktree.
import assert from "node:assert/strict";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createHost } from "../workflows/lib/ports/host.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { FakeClock } from "./fakes/engine.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);
const started: ChildProcess[] = [];
after(() => { for (const child of started) try { process.kill(-(child.pid ?? 0), "SIGKILL"); } catch { /* gone */ } });

// An earlier attempt's command: a group that the pidfile of `dir` names. The pidfile of a linked worktree is in the main
// repository's git dir, which `git worktree remove` leaves alone.
const leaveGroupFor = async (gitCommon: string, dir: string): Promise<number> => {
  const child = spawn("sh", ["-c", "sleep 30 & sleep 30"], { detached: true, stdio: "ignore" });
  started.push(child);
  await new Promise((resolve) => child.once("spawn", resolve));
  assert.ok(child.pid !== undefined);
  const file = `${gitCommon}/cf-shell-pids/${encodeURIComponent(dir)}.pid`;
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, `${child.pid}\n`);
  return child.pid;
};
const isGone = (pgid: number): boolean => {
  try { process.kill(-pgid, 0); return false; } catch { return true; }
};
const waitGone = async (pgid: number): Promise<boolean> => {
  for (let i = 0; i < 80 && !isGone(pgid); i++) await new Promise((r) => setTimeout(r, 25));
  return isGone(pgid);
};

// The fake's worktrees are not on disk; a command needs its directory, and a linked worktree's `.git` file, to run in.
class DiskGit extends FakeGit {
  readonly gitCommon = makeTempDir("cf-ops-leftover-git-");

  private materialize(dir: string): void {
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, ".git"), `gitdir: ${this.gitCommon}/worktrees/${basename(dir)}\n`);
  }

  override async addWorktree(args: Parameters<FakeGit["addWorktree"]>[0]): ReturnType<FakeGit["addWorktree"]> {
    const added = await super.addWorktree(args);
    if (added.ok) this.materialize(args.dir);
    return added;
  }

  override async addWorktreeAt(args: Parameters<FakeGit["addWorktreeAt"]>[0]): ReturnType<FakeGit["addWorktreeAt"]> {
    const added = await super.addWorktreeAt(args);
    if (added.ok) this.materialize(args.dir);
    return added;
  }
}

const setup = async () => {
  const git = new DiskGit();
  const remote = await git.createRemote({ "a.txt": "base" });
  const project = await git.clone(remote);
  const tempDir = makeTempDir("cf-ops-leftover-");
  const logs: string[] = [];
  const shell = createShell({ policy, serverPath: undefined, log: (line) => logs.push(line) });
  const ops = createRepoOps({ policy, git, shell, github: new FakeGitHub(new FakeClock()), host: createHost({ log: () => {} }), tempDir });
  return { git, project, tempDir, logs, ops };
};

test("live: the post-merge command of an interrupted attempt is ended before the re-run's command starts", async () => {
  const { git, project, tempDir, logs, ops } = await setup();
  const runId = "run:live1";
  const pgid = await leaveGroupFor(git.gitCommon, `${tempDir}/${policy.liveDirName(runId)}`);
  const result = await ops.git.live({ project, baseRef: "main", runId, command: "true", timeoutMinutes: 1 });
  assert.equal(result.ok, true, result.tail);
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
  assert.equal(logs.length, 1, logs.join("\n"));
});

test("redCheck: the red-test run of an interrupted attempt is ended before the re-run's test starts", async () => {
  const { git, project, tempDir, logs, ops } = await setup();
  const runId = "run:red1";
  await git.checkout(project, "feat", true);
  await git.commit(project, { "t3/tests/new.test.ts": "new test" }, "a test");
  const pgid = await leaveGroupFor(git.gitCommon, `${tempDir}/${policy.redDirName(runId)}`);
  const result = await ops.git.redCheck({ worktree: project, project, baseRef: "main", runId, testCommand: "true {{file}}" });
  assert.deepEqual(result.files, [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "passes" }]);
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
  assert.equal(logs.length, 1, logs.join("\n"));
});
