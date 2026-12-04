// The shell port (cf-ports task 5, L59): the commands a repo config names (verifyCommand, e2eCommand, postMerge.command)
// run only here. The adapter owns `sh -lc`, the server PATH put back in front of the login shell's (#81), the process
// group, the timeout and the cut of the output; the pipeline sees one of three typed results, never an exit code
// plus raw output. The pure parts (policy.shellArgs, settleRun, describeRun, liveTail) have table tests; the real
// adapter and the fake (t3/tests/fakes/shell.ts) run one contract suite (t3/tests/contract/shell.contract.ts).
// A pidfile (in the git dir, named by the directory) holds the process group of the command running there: a re-run of the step (hot reload, engine
// interrupt) ends the group an interrupted attempt left behind before it spawns its own, and removes the file when it settles.
import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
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
  readonly log?: (line: string) => void;
};

// Where policy.pidfilePath puts the file of `cwd`: read from its `.git` (a directory, or the file of a linked worktree), no git spawned.
export const pidfileOf = (policy: typeof PolicyModule, cwd: string): string => {
  const dotGit = `${cwd}/.git`;
  try {
    const dot: PolicyModule.DotGit = statSync(dotGit).isDirectory() ? { kind: "dir" } : { kind: "file", text: readFileSync(dotGit, "utf8") };
    return policy.pidfilePath(cwd, dot);
  } catch {
    return policy.pidfilePath(cwd, { kind: "none" });
  }
};

const readGroup = (policy: typeof PolicyModule, pid: number | "self"): number | null => {
  try { return policy.groupOfStat(readFileSync(`/proc/${pid}/stat`, "utf8")); } catch { return null; }
};

const isGroupAlive = (pgid: number): boolean => {
  try { process.kill(-pgid, 0); return true; } catch (error) { return (error as NodeJS.ErrnoException).code === "EPERM"; }
};

// Ends the group an earlier attempt of the same step left in this directory; returns its id, or null when there was none.
export const killLeftoverGroup = (policy: typeof PolicyModule, cwd: string, log: (line: string) => void): number | null => {
  let text: string;
  try { text = readFileSync(pidfileOf(policy, cwd), "utf8"); } catch { return null; }
  const pgid = policy.parseGroupId(text);
  // no group id, nothing to end: a signal to group 0 would be the caller's own group
  if (pgid === null) return null;
  const facts = { isAlive: isGroupAlive(pgid), leaderGroup: readGroup(policy, pgid), ownGroups: [process.pid, process.ppid, readGroup(policy, "self")] };
  if (!policy.shouldKillGroup(pgid, facts)) return null;
  try { process.kill(-pgid, "SIGKILL"); } catch { return null; }
  log(`shell: killed process group ${pgid} left by an earlier run in ${cwd}`);
  return pgid;
};

export const claimPidfile = (path: string, pgid: number): void => {
  try { mkdirSync(path.slice(0, path.lastIndexOf("/")), { recursive: true }); writeFileSync(path, `${pgid}\n`); } catch { /* no pidfile, no cleanup next run */ }
};

// Only the owner removes it: an attempt killed by its re-run settles after the re-run wrote its own group.
export const releasePidfile = (policy: typeof PolicyModule, path: string, pgid: number): void => {
  try { if (policy.parseGroupId(readFileSync(path, "utf8")) === pgid) rmSync(path); } catch { /* already gone */ }
};

export const createShell = (cfg: ShellConfig): ShellPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  return {
    runConfigured: (command, run) =>
      new Promise<ShellResult>((resolve) => {
        killLeftoverGroup(cfg.policy, run.cwd, log);
        const pidfile = pidfileOf(cfg.policy, run.cwd);
        const child = spawn("sh", [...cfg.policy.shellArgs(command, cfg.serverPath)], {
          cwd: run.cwd,
          env: { ...process.env, ...run.env },
          // its own process group, so a timeout ends the whole tree (make, its children), not only the shell
          detached: true,
          stdio: ["ignore", "pipe", "pipe"],
        });
        if (child.pid !== undefined) claimPidfile(pidfile, child.pid);
        let output = "";
        let isSettled = false;
        const finish = (raw: PolicyModule.RawRun): void => {
          if (isSettled) return;
          isSettled = true;
          clearTimeout(timer);
          if (child.pid !== undefined) releasePidfile(cfg.policy, pidfile, child.pid);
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
  };
};
