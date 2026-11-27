// The shell port (cf-ports task 5, L59): the commands a repo config names (verifyCommand, e2eCommand, postMerge.command)
// run only here. The adapter owns `sh -lc`, the server PATH put back in front of the login shell's (#81), the process
// group, the timeout and the cut of the output; the pipeline sees one of three typed results, never an exit code
// plus raw output. The pure parts (policy.shellArgs, settleRun, describeRun, liveTail) have table tests; the real
// adapter and the fake (t3/tests/fakes/shell.ts) run one contract suite (t3/tests/contract/shell.contract.ts).
import { spawn } from "node:child_process";
import type * as PolicyModule from "../policy.ts";

export type ShellRun = {
  readonly cwd: string;
  readonly timeoutMinutes: number;
  // Added to the server's environment for this command only.
  readonly env?: Readonly<Record<string, string>>;
};

export type ShellResult = PolicyModule.CommandRun;

export interface ShellPort {
  runConfigured(command: string, run: ShellRun): Promise<ShellResult>;
}

// Only the end of the output is ever returned, so only the end is kept while the command runs.
const KEPT_OUTPUT_CHARS = 1024 * 1024;
const MILLISECONDS_PER_MINUTE = 60_000;

export type ShellConfig = {
  // policy.ts comes in as an argument (a static import would be served from the T3 module cache after a change there).
  readonly policy: typeof PolicyModule;
  // The server's PATH, put back in front of every command (a login shell resets it).
  readonly serverPath: string | undefined;
};

export const createShell = (cfg: ShellConfig): ShellPort => ({
  runConfigured: (command, run) =>
    new Promise<ShellResult>((resolve) => {
      const child = spawn("sh", [...cfg.policy.shellArgs(command, cfg.serverPath)], {
        cwd: run.cwd,
        env: { ...process.env, ...run.env },
        // its own process group, so a timeout ends the whole tree (make, its children), not only the shell
        detached: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
      let output = "";
      let isSettled = false;
      const finish = (raw: PolicyModule.RawRun): void => {
        if (isSettled) return;
        isSettled = true;
        clearTimeout(timer);
        resolve(cfg.policy.settleRun(raw, cfg.policy.liveTail));
      };
      const timer = setTimeout(() => {
        // the group may already be gone: nothing left to kill
        if (child.pid !== undefined) try { process.kill(-child.pid, "SIGKILL"); } catch { /* already exited */ }
        finish({ exitCode: null, isTimedOut: true, output });
      }, Math.max(1, Math.round(run.timeoutMinutes * MILLISECONDS_PER_MINUTE)));
      const keep = (chunk: string): void => { output = (output + chunk).slice(-KEPT_OUTPUT_CHARS); };
      child.stdout.setEncoding("utf8").on("data", keep);
      child.stderr.setEncoding("utf8").on("data", keep);
      child.on("error", (error) => finish({ exitCode: 1, isTimedOut: false, output: `${output}${error.message}` }));
      child.on("close", (exitCode) => finish({ exitCode, isTimedOut: false, output }));
    }),
});
