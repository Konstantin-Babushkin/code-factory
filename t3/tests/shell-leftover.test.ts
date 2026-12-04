// T-0104: a re-run of a step (hot reload, engine interrupt) must not leave the interrupted attempt's verify/e2e running
// beside it. Written against the pidfile's documented place only (`<git dir>/cf-shell-pids/<encoded cwd>.pid`, `<cwd>/.cf-shell.pid` outside git, no helper
// from the adapter), so it also runs on code that has no such file: there it fails because the leftover group lives on.
import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, realpathSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);
const started: ChildProcess[] = [];
after(() => { for (const child of started) try { process.kill(-(child.pid ?? 0), "SIGKILL"); } catch { /* gone */ } });

// In a plain repository the file is in its `.git`; in a linked worktree, in the main repository's `.git`.
const pidfileIn = (gitDir: string, cwd: string): string => `${gitDir}/cf-shell-pids/${encodeURIComponent(cwd)}.pid`;
const leave = (file: string, pgid: number): void => {
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, `${pgid}\n`);
};
const git = (cwd: string, ...args: string[]): void => { execFileSync("git", args, { cwd, env: { ...process.env, GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@t", GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@t" } }); };
const gitRepo = (): string => {
  const repo = realpathSync(makeTempDir("cf-shell-leftover-"));
  execFileSync("git", ["init", "-q", "-b", "main"], { cwd: repo });
  return repo;
};
const leftoverGroup = async (): Promise<number> => {
  const child = spawn("sh", ["-c", "sleep 30 & sleep 30"], { detached: true, stdio: "ignore" });
  started.push(child);
  await new Promise((resolve) => child.once("spawn", resolve));
  assert.ok(child.pid !== undefined);
  return child.pid;
};
const isGone = (pgid: number): boolean => {
  try { process.kill(-pgid, 0); return false; } catch { return true; }
};
const waitGone = async (pgid: number): Promise<boolean> => {
  for (let i = 0; i < 80 && !isGone(pgid); i++) await new Promise((r) => setTimeout(r, 25));
  return isGone(pgid);
};
const shell = (logs: string[] = []) => createShell({ policy, serverPath: undefined, log: (line) => logs.push(line) });

test("a command ends the process group an earlier attempt left for the same git work tree", async () => {
  const cwd = gitRepo();
  const pgid = await leftoverGroup();
  leave(pidfileIn(`${cwd}/.git`, cwd), pgid);
  const logs: string[] = [];
  assert.deepEqual(await shell(logs).runConfigured("true", { cwd, timeoutMinutes: 1 }), { ok: true, tail: "" });
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
  assert.equal(logs.length, 1, logs.join("\n"));
  assert.equal(existsSync(pidfileIn(`${cwd}/.git`, cwd)), false);
});

test("a command ends the process group an earlier attempt left in a directory that is not a git work tree", async () => {
  const cwd = realpathSync(makeTempDir("cf-shell-leftover-plain-"));
  const pgid = await leftoverGroup();
  leave(join(cwd, ".cf-shell.pid"), pgid);
  await shell().runConfigured("true", { cwd, timeoutMinutes: 1 });
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
  assert.equal(existsSync(join(cwd, ".cf-shell.pid")), false);
});

test("the leftover is ended although the linked worktree was removed and added again before the run (post-merge, red check)", async () => {
  const repo = gitRepo();
  git(repo, "commit", "-q", "--allow-empty", "-m", "init");
  const cwd = join(realpathSync(makeTempDir("cf-shell-leftover-wt-")), "wt");
  git(repo, "worktree", "add", "-q", "--detach", cwd);
  const pgid = await leftoverGroup();
  leave(pidfileIn(`${repo}/.git`, cwd), pgid);
  git(repo, "worktree", "remove", "--force", cwd);
  git(repo, "worktree", "prune");
  git(repo, "worktree", "add", "-q", "--detach", cwd);
  await shell().runConfigured("true", { cwd, timeoutMinutes: 1 });
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
});

test("the running command's group is recorded in the git dir, and git status stays clean", async () => {
  const cwd = gitRepo();
  const file = pidfileIn(`${cwd}/.git`, cwd);
  const command = `test "$(cat '${file}')" = "$$" && git status --porcelain --untracked-files=all`;
  assert.deepEqual(await shell().runConfigured(command, { cwd, timeoutMinutes: 1 }), { ok: true, tail: "" });
  assert.equal(existsSync(file), false);
});
