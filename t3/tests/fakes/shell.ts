// A fake of the shell port: commands are small programs the test teaches it, with the same result mapping
// (policy.settleRun) and the same output cut as the real adapter. The contract suite keeps it honest.
import { existsSync } from "node:fs";

import * as policy from "../../workflows/lib/policy.ts";
import type { ShellPort, ShellResult, ShellRun } from "../../workflows/lib/ports/shell.ts";

export type FakeProcessContext = { readonly path: string; readonly cwd: string; readonly env: Readonly<Record<string, string>> };
export type FakeProgram = (context: FakeProcessContext) => { readonly exitCode: number; readonly output: string; readonly runsMinutes?: number };

const BASE_PATH = "/usr/bin:/bin";

export class FakeShell implements ShellPort {
  readonly calls: { readonly command: string; readonly run: ShellRun }[] = [];
  private readonly programs = new Map<string, FakeProgram>();

  private readonly serverPath: string | undefined;

  constructor(serverPath: string | undefined = undefined) {
    this.serverPath = serverPath;
  }

  teach(command: string, program: FakeProgram): void {
    this.programs.set(command, program);
  }

  async runConfigured(command: string, run: ShellRun): Promise<ShellResult> {
    this.calls.push({ command, run });
    if (!existsSync(run.cwd)) return policy.settleRun({ exitCode: 1, isTimedOut: false, output: `spawn sh ENOENT: ${run.cwd}` }, policy.liveTail);
    const path = this.serverPath ? `${this.serverPath}:${BASE_PATH}` : BASE_PATH;
    const program = this.programs.get(command) ?? builtIn(command);
    const done = program({ path, cwd: run.cwd, env: run.env ?? {} });
    const isTimedOut = (done.runsMinutes ?? 0) > run.timeoutMinutes;
    return policy.settleRun({ exitCode: done.exitCode, isTimedOut, output: done.output }, policy.liveTail);
  }
}

const builtIn = (command: string): FakeProgram => {
  if (command === "true") return () => ({ exitCode: 0, output: "" });
  if (command === "false") return () => ({ exitCode: 1, output: "" });
  const exit = /^exit (\d+)$/.exec(command);
  if (exit) return () => ({ exitCode: Number(exit[1]), output: "" });
  throw new Error(`FakeShell does not know the command "${command}": teach it`);
};
