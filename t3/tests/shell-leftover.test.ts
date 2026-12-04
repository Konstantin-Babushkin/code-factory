// T-0104: a re-run of a step (hot reload, engine interrupt) must not leave the interrupted attempt's verify/e2e running
// beside it. Written against the pidfile's documented place only (`<tmpdir>/cf-shell-pids/<encoded cwd>.pid`, no helper
// from the adapter), so it also runs on code that has no such file: there it fails because the leftover group lives on.
import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);
const started: ChildProcess[] = [];
after(() => { for (const child of started) try { process.kill(-(child.pid ?? 0), "SIGKILL"); } catch { /* gone */ } });

const PID_DIR = `${tmpdir()}/cf-shell-pids`;
const pidfileOf = (cwd: string): string => `${PID_DIR}/${encodeURIComponent(cwd)}.pid`;
const leave = (cwd: string, pgid: number): void => {
  mkdirSync(PID_DIR, { recursive: true });
  writeFileSync(pidfileOf(cwd), `${pgid}\n`);
};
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

test("a command ends the process group an earlier attempt left for the same directory", async () => {
  const cwd = gitRepo();
  const pgid = await leftoverGroup();
  leave(cwd, pgid);
  const logs: string[] = [];
  assert.deepEqual(await shell(logs).runConfigured("true", { cwd, timeoutMinutes: 1 }), { ok: true, tail: "" });
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
  assert.equal(logs.length, 1, logs.join("\n"));
  assert.equal(existsSync(pidfileOf(cwd)), false);
});

test("the leftover is ended although the directory was removed and made again before the run (post-merge, red check)", async () => {
  const cwd = realpathSync(makeTempDir("cf-shell-leftover-redone-"));
  const pgid = await leftoverGroup();
  leave(cwd, pgid);
  rmSync(cwd, { recursive: true, force: true });
  mkdirSync(cwd);
  await shell().runConfigured("true", { cwd, timeoutMinutes: 1 });
  assert.ok(await waitGone(pgid), "the leftover group is still alive");
});

test("the running command's group is recorded outside the work tree, and git status stays clean", async () => {
  const cwd = gitRepo();
  const command = `test "$(cat '${pidfileOf(cwd)}')" = "$$" && git status --porcelain --untracked-files=all`;
  assert.deepEqual(await shell().runConfigured(command, { cwd, timeoutMinutes: 1 }), { ok: true, tail: "" });
  assert.equal(existsSync(pidfileOf(cwd)), false);
});
