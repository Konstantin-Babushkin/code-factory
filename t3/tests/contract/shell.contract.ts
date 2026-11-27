// The contract of the shell port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/shell-contract.test.ts). What the pipeline may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import type { ShellPort } from "../../workflows/lib/ports/shell.ts";
import type { FakeProgram } from "../fakes/shell.ts";

export type ShellSubject = {
  readonly name: string;
  readonly make: (serverPath: string | undefined) => ShellPort;
  // Only the fake runs no process: it is told what the command does. The real adapter ignores this.
  readonly teach?: (port: ShellPort, command: string, program: FakeProgram) => void;
};

const PRINTS_PATH = 'printf %s "$PATH"';
const PRINTS_LONG_OUTPUT = "head -c 10000 /dev/zero | tr '\\0' x; printf END";
const PRINTS_BOTH_STREAMS = "echo to-stdout; echo to-stderr >&2; exit 2";
const SLEEPS = "sleep 30";
const TINY_TIMEOUT_MINUTES = 0.002;

export const shellContract = (subject: ShellSubject): void => {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), "cf-shell-")));
  after(() => rmSync(dir, { recursive: true, force: true }));
  const run = (port: ShellPort, command: string, extra: { timeoutMinutes?: number; env?: Record<string, string> } = {}) =>
    port.runConfigured(command, { cwd: dir, timeoutMinutes: extra.timeoutMinutes ?? 1, ...(extra.env ? { env: extra.env } : {}) });

  describe(`shell port: ${subject.name}`, () => {
    test("a command that exits 0 is ok", async () => {
      assert.deepEqual(await run(subject.make(undefined), "true"), { ok: true, tail: "" });
    });

    test("a command that exits 1 is failed with code 1", async () => {
      assert.deepEqual(await run(subject.make(undefined), "false"), { failed: true, exitCode: 1, tail: "" });
    });

    test("a command that exits 3 is failed with code 3", async () => {
      assert.deepEqual(await run(subject.make(undefined), "exit 3"), { failed: true, exitCode: 3, tail: "" });
    });

    test("a command that outlives its timeout is timed out, and the call returns well before the command would end", async () => {
      const port = subject.make(undefined);
      subject.teach?.(port, SLEEPS, () => ({ exitCode: 0, output: "", runsMinutes: 0.5 }));
      const started = Date.now();
      const result = await run(port, SLEEPS, { timeoutMinutes: TINY_TIMEOUT_MINUTES });
      assert.ok("timedOut" in result, JSON.stringify(result));
      assert.ok(Date.now() - started < 10_000, "the call waited for the command");
    });

    test("the server PATH stands in front of the shell's own PATH", async () => {
      const prefix = "/srv/cf-server-bin";
      const port = subject.make(`${prefix}:/usr/bin:/bin`);
      subject.teach?.(port, PRINTS_PATH, (context) => ({ exitCode: 0, output: context.path }));
      const result = await run(port, PRINTS_PATH);
      assert.ok("ok" in result);
      assert.ok(result.tail.startsWith(`${prefix}:`), result.tail);
    });

    test("output longer than the limit is cut to its end, marked with an ellipsis", async () => {
      const port = subject.make(undefined);
      subject.teach?.(port, PRINTS_LONG_OUTPUT, () => ({ exitCode: 0, output: `${"x".repeat(10_000)}END` }));
      const result = await run(port, PRINTS_LONG_OUTPUT);
      assert.ok("ok" in result);
      assert.equal(result.tail.length, 4000);
      assert.ok(result.tail.startsWith("…x"));
      assert.ok(result.tail.endsWith("xxEND"));
    });

    test("stdout and stderr are both in the tail", async () => {
      const port = subject.make(undefined);
      subject.teach?.(port, PRINTS_BOTH_STREAMS, () => ({ exitCode: 2, output: "to-stdout\nto-stderr\n" }));
      const result = await run(port, PRINTS_BOTH_STREAMS);
      assert.ok("failed" in result);
      assert.equal(result.exitCode, 2);
      assert.match(result.tail, /to-stdout/);
      assert.match(result.tail, /to-stderr/);
    });

    test("the command runs in the given directory and sees the extra environment", async () => {
      const port = subject.make(undefined);
      const command = 'printf "%s %s" "$PWD" "$CF_CONTRACT_VALUE"';
      subject.teach?.(port, command, (context) => ({ exitCode: 0, output: `${context.cwd} ${context.env.CF_CONTRACT_VALUE ?? ""}` }));
      assert.deepEqual(await run(port, command, { env: { CF_CONTRACT_VALUE: "seen" } }), { ok: true, tail: `${dir} seen` });
    });

    test("a directory that does not exist is a failed command, not a thrown error", async () => {
      const result = await subject.make(undefined).runConfigured("true", { cwd: join(dir, "missing"), timeoutMinutes: 1 });
      assert.ok("failed" in result, JSON.stringify(result));
    });
  });
};
