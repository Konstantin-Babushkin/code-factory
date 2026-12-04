// The contract of the shell port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/shell-contract.test.ts). What the pipeline may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { after, describe, test } from "node:test";

import * as policy from "../../workflows/lib/policy.ts";
import { pidfileOf, type ShellPort } from "../../workflows/lib/ports/shell.ts";
import type { FakeProgram } from "../fakes/shell.ts";
import { makeTempDir, removeTempDirs } from "../fakes/temp-dirs.ts";

export type ShellSubject = {
  readonly name: string;
  readonly make: (serverPath: string | undefined, log: (line: string) => void) => ShellPort;
  // Only the real adapter runs processes that can outlive their step.
  readonly isReal: boolean;
  // Only the fake runs no process: it is told what the command does. The real adapter ignores this.
  readonly teach?: (port: ShellPort, command: string, program: FakeProgram) => void;
};

const PRINTS_PATH = 'printf %s "$PATH"';
const PRINTS_LONG_OUTPUT = "head -c 10000 /dev/zero | tr '\\0' x; printf END";
const PRINTS_BOTH_STREAMS = "echo to-stdout; echo to-stderr >&2; exit 2";
const SLEEPS = "sleep 30";
const TINY_TIMEOUT_MINUTES = 0.002;
const noLog = (): void => {};
// A shell with a background child: one group of two processes, `sleep` outlives the shell if only the shell is killed.
const GROUP_PROGRAM = "sleep 30 & sleep 30";
const showsGitState = (pidfile: string): string => `test -s '${pidfile}' && git status --porcelain --untracked-files=all && echo claimed`;
const GIT_ENV = { GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@t", GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@t" };

const git = (cwd: string, ...args: string[]): string => execFileSync("git", args, { cwd, env: { ...process.env, ...GIT_ENV }, encoding: "utf8" });
const isGroupGone = (pgid: number): boolean => {
  try { process.kill(-pgid, 0); return false; } catch { return true; }
};
const until = async (isDone: () => boolean): Promise<boolean> => {
  for (let i = 0; i < 200 && !isDone(); i++) await new Promise((r) => setTimeout(r, 25));
  return isDone();
};

export const shellContract = (subject: ShellSubject): void => {
  const dir = realpathSync(makeTempDir("cf-shell-"));
  after(removeTempDirs);
  const run = (port: ShellPort, command: string, extra: { timeoutMinutes?: number; env?: Record<string, string> } = {}) =>
    port.runConfigured(command, { cwd: dir, timeoutMinutes: extra.timeoutMinutes ?? 1, ...(extra.env ? { env: extra.env } : {}) });

  describe(`shell port: ${subject.name}`, () => {
    test("a command that exits 0 is ok", async () => {
      assert.deepEqual(await run(subject.make(undefined, noLog), "true"), { ok: true, tail: "" });
    });

    test("a command that exits 1 is failed with code 1", async () => {
      assert.deepEqual(await run(subject.make(undefined, noLog), "false"), { failed: true, exitCode: 1, tail: "" });
    });

    test("a command that exits 3 is failed with code 3", async () => {
      assert.deepEqual(await run(subject.make(undefined, noLog), "exit 3"), { failed: true, exitCode: 3, tail: "" });
    });

    test("a command that outlives its timeout is timed out, and the call returns well before the command would end", async () => {
      const port = subject.make(undefined, noLog);
      subject.teach?.(port, SLEEPS, () => ({ exitCode: 0, output: "", runsMinutes: 0.5 }));
      const started = Date.now();
      const result = await run(port, SLEEPS, { timeoutMinutes: TINY_TIMEOUT_MINUTES });
      assert.ok("timedOut" in result, JSON.stringify(result));
      assert.ok(Date.now() - started < 10_000, "the call waited for the command");
    });

    test("the server PATH stands in front of the shell's own PATH", async () => {
      const prefix = "/srv/cf-server-bin";
      const port = subject.make(`${prefix}:/usr/bin:/bin`, noLog);
      subject.teach?.(port, PRINTS_PATH, (context) => ({ exitCode: 0, output: context.path }));
      const result = await run(port, PRINTS_PATH);
      assert.ok("ok" in result);
      assert.ok(result.tail.startsWith(`${prefix}:`), result.tail);
    });

    test("output longer than the limit is cut to its end, marked with an ellipsis", async () => {
      const port = subject.make(undefined, noLog);
      subject.teach?.(port, PRINTS_LONG_OUTPUT, () => ({ exitCode: 0, output: `${"x".repeat(10_000)}END` }));
      const result = await run(port, PRINTS_LONG_OUTPUT);
      assert.ok("ok" in result);
      assert.equal(result.tail.length, 4000);
      assert.ok(result.tail.startsWith("…x"));
      assert.ok(result.tail.endsWith("xxEND"));
    });

    test("stdout and stderr are both in the tail", async () => {
      const port = subject.make(undefined, noLog);
      subject.teach?.(port, PRINTS_BOTH_STREAMS, () => ({ exitCode: 2, output: "to-stdout\nto-stderr\n" }));
      const result = await run(port, PRINTS_BOTH_STREAMS);
      assert.ok("failed" in result);
      assert.equal(result.exitCode, 2);
      assert.match(result.tail, /to-stdout/);
      assert.match(result.tail, /to-stderr/);
    });

    test("the command runs in the given directory and sees the extra environment", async () => {
      const port = subject.make(undefined, noLog);
      const command = 'printf "%s %s" "$PWD" "$CF_CONTRACT_VALUE"';
      subject.teach?.(port, command, (context) => ({ exitCode: 0, output: `${context.cwd} ${context.env.CF_CONTRACT_VALUE ?? ""}` }));
      assert.deepEqual(await run(port, command, { env: { CF_CONTRACT_VALUE: "seen" } }), { ok: true, tail: `${dir} seen` });
    });

    test("a directory that does not exist is a failed command, not a thrown error", async () => {
      const result = await subject.make(undefined, noLog).runConfigured("true", { cwd: join(dir, "missing"), timeoutMinutes: 1 });
      assert.ok("failed" in result, JSON.stringify(result));
    });
    describe("a run left by an interrupted attempt of the same step", () => {
      const started: ChildProcess[] = [];
      after(() => { for (const child of started) try { process.kill(-(child.pid ?? 0), "SIGKILL"); } catch { /* gone */ } });

      const startGroup = async (): Promise<number> => {
        const child = spawn("sh", ["-c", GROUP_PROGRAM], { detached: true, stdio: "ignore" });
        started.push(child);
        await new Promise((resolve) => child.once("spawn", resolve));
        assert.ok(child.pid !== undefined);
        return child.pid;
      };
      const leave = (cwd: string, text: string): string => {
        const file = pidfileOf(policy, cwd);
        mkdirSync(dirname(file), { recursive: true });
        writeFileSync(file, text);
        return file;
      };
      const runLogged = async (cwd: string, command = "true"): Promise<{ result: Awaited<ReturnType<ShellPort["runConfigured"]>>; logs: string[] }> => {
        const logs: string[] = [];
        const result = await subject.make(undefined, (line) => logs.push(line)).runConfigured(command, { cwd, timeoutMinutes: 1 });
        return { result, logs };
      };

      test("a live group it names is killed before the new command runs, with one log line", async () => {
        const cwd = makeTempDir("cf-shell-left-");
        const pgid = await startGroup();
        leave(cwd, `${pgid}\n`);
        const { result, logs } = await runLogged(cwd);
        assert.deepEqual(result, { ok: true, tail: "" });
        assert.ok(await until(() => isGroupGone(pgid)), "the leftover group is still alive");
        assert.equal(logs.length, 1, logs.join("\n"));
        assert.match(logs[0] ?? "", new RegExp(`\\b${pgid}\\b`));
      });

      test("the file outlives the linked worktree: a leftover is still killed after the worktree is removed and added again", async () => {
        const repo = realpathSync(makeTempDir("cf-shell-redone-main-"));
        git(repo, "init", "-q", "-b", "main");
        git(repo, "commit", "-q", "--allow-empty", "-m", "init");
        const cwd = join(realpathSync(makeTempDir("cf-shell-redone-")), "wt");
        git(repo, "worktree", "add", "-q", "--detach", cwd);
        const pgid = await startGroup();
        leave(cwd, `${pgid}\n`);
        git(repo, "worktree", "remove", "--force", cwd);
        git(repo, "worktree", "prune");
        git(repo, "worktree", "add", "-q", "--detach", cwd);
        const { result, logs } = await runLogged(cwd);
        assert.deepEqual(result, { ok: true, tail: "" });
        assert.ok(await until(() => isGroupGone(pgid)), "the leftover group is still alive");
        assert.equal(logs.length, 1, logs.join("\n"));
      });

      test("a file naming a dead process is ignored", async () => {
        const cwd = makeTempDir("cf-shell-stale-");
        const done = spawn("true", [], { stdio: "ignore" });
        await new Promise((resolve) => done.once("close", resolve));
        leave(cwd, `${done.pid}\n`);
        const { result, logs } = await runLogged(cwd);
        assert.deepEqual(result, { ok: true, tail: "" });
        assert.deepEqual(logs, []);
      });

      test("a file that holds no group id is ignored", async () => {
        const cwd = makeTempDir("cf-shell-junk-");
        leave(cwd, "not a pid");
        const { result, logs } = await runLogged(cwd);
        assert.deepEqual(result, { ok: true, tail: "" });
        assert.deepEqual(logs, []);
        assert.equal(existsSync(pidfileOf(policy, cwd)), false);
      });

      test("a live process that leads no group is not killed", async () => {
        const cwd = makeTempDir("cf-shell-member-");
        const bystander = spawn("sleep", ["30"], { stdio: "ignore" });
        started.push(bystander);
        await new Promise((resolve) => bystander.once("spawn", resolve));
        leave(cwd, `${bystander.pid}\n`);
        const { logs } = await runLogged(cwd);
        assert.deepEqual(logs, []);
        assert.doesNotThrow(() => process.kill(bystander.pid ?? 0, 0));
        bystander.kill("SIGKILL");
      });

      test("a run does not remove the file of the run that killed it", { skip: !subject.isReal }, async () => {
        const cwd = makeTempDir("cf-shell-race-");
        const file = pidfileOf(policy, cwd);
        const port = subject.make(undefined, noLog);
        const old = port.runConfigured("sleep 30", { cwd, timeoutMinutes: 1 });
        assert.ok(await until(() => existsSync(file)));
        const oldGroup = readFileSync(file, "utf8").trim();
        const again = port.runConfigured("sleep 1", { cwd, timeoutMinutes: 1 });
        assert.ok("failed" in (await old));
        const newGroup = policy.parseGroupId(readFileSync(file, "utf8"));
        assert.ok(newGroup !== null && String(newGroup) !== oldGroup, "the new run's file was removed or overwritten");
        assert.ok("ok" in (await again));
        assert.equal(existsSync(file), false);
      });
    });

    describe("the file that tracks a run", () => {
      for (const [name, command, timeoutMinutes] of [["ok", "true", 1], ["failed", "false", 1], ["timed out", SLEEPS, TINY_TIMEOUT_MINUTES]] as const) {
        test(`is gone after a run that is ${name}`, async () => {
          const cwd = makeTempDir("cf-shell-gone-");
          const port = subject.make(undefined, noLog);
          subject.teach?.(port, SLEEPS, () => ({ exitCode: 0, output: "", runsMinutes: 0.5 }));
          await port.runConfigured(command, { cwd, timeoutMinutes });
          assert.equal(existsSync(pidfileOf(policy, cwd)), false);
        });
      }

      test("is gone when the directory does not exist, and the run is failed", async () => {
        const cwd = join(dir, "never-made");
        const result = await subject.make(undefined, noLog).runConfigured("true", { cwd, timeoutMinutes: 1 });
        assert.ok("failed" in result);
        assert.equal(existsSync(pidfileOf(policy, cwd)), false);
      });

      const repos: ReadonlyArray<[string, () => string]> = [
        ["a plain repository", () => {
          const repo = realpathSync(makeTempDir("cf-shell-repo-"));
          git(repo, "init", "-q", "-b", "main");
          git(repo, "commit", "-q", "--allow-empty", "-m", "init");
          return repo;
        }],
        ["a linked worktree", () => {
          const repo = realpathSync(makeTempDir("cf-shell-main-"));
          git(repo, "init", "-q", "-b", "main");
          git(repo, "commit", "-q", "--allow-empty", "-m", "init");
          const linked = join(realpathSync(makeTempDir("cf-shell-linked-")), "wt");
          git(repo, "worktree", "add", "-q", "-b", "linked", linked);
          return linked;
        }],
      ];
      for (const [name, make] of repos) {
        test(`never shows as a change in ${name}, before, during and after the run`, async () => {
          const cwd = make();
          assert.equal(git(cwd, "status", "--porcelain"), "");
          const port = subject.make(undefined, noLog);
          // the fake runs no shell: this program does what the command does
          const command = showsGitState(pidfileOf(policy, cwd));
          subject.teach?.(port, command, (context) => ({ exitCode: 0, output: execFileSync("sh", ["-c", command], { cwd: context.cwd, encoding: "utf8" }) }));
          assert.deepEqual(await port.runConfigured(command, { cwd, timeoutMinutes: 1 }), { ok: true, tail: "claimed\n" });
          assert.equal(git(cwd, "status", "--porcelain"), "");
        });
      }

      test("is a hidden file in a directory that is not a git work tree", () => {
        const cwd = makeTempDir("cf-shell-plain-");
        assert.equal(pidfileOf(policy, cwd), join(cwd, ".cf-shell.pid"));
      });
    });
  });
};
