// The `threads` scene of `make contract.live` (T-0251, L76): the thread-ending port (lib/ports/t3mcp.ts) against a real T3
// server. A throwaway second server (throwaway-t3.ts, never the live one) runs an agent thread that starts a background
// process and ends its turn: the thread is `waiting` and the process lives. The port ends the thread; T3 must then report the
// thread out of its turn and the process must be gone. The fake of the port cannot show that T3 interrupts a `waiting` thread.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { createThreadEnder } from "../../workflows/lib/ports/t3mcp.ts";
import type { T3CliPort } from "../../workflows/lib/ports/t3cli.ts";
import { probeHost, type ProbeHostDeps } from "./probe-run.ts";
import type { Scene } from "./runner.ts";

const MODEL = { instanceId: "claudeAgent", model: "claude-haiku-5-5" };
const WAIT_TRIES = 120;
const END_TRIES = 20;

export type ThreadsSceneDeps = ProbeHostDeps & {
  readonly cliFor: (baseDir: string) => T3CliPort;
  readonly sleep: (ms: number) => Promise<void>;
  readonly pollMs: number;
  readonly log: (line: string) => void;
  // The throwaway server's agent needs the provider credential; a host without it cannot run the scene.
  readonly hasProviderCredential: () => boolean;
  readonly isProcessAlive: (pid: number) => boolean;
};

const brief = (pidFile: string): string =>
  `Run with the Bash tool parameter run_in_background=true: bash -c 'echo $$ > ${pidFile}; sleep 900'. Then call the t3_background_wait tool with that background task's id, so that the thread waits on it; do not end your turn before the task has finished and do nothing else.`;

export const threadsScene = (deps: ThreadsSceneDeps): Scene => {
  const host = probeHost(deps);
  const workDirs: string[] = [];
  const poll = async <T>(tries: number, read: () => Promise<T | null>): Promise<T | null> => {
    for (let i = 0; i < tries; i++) {
      const value = await read();
      if (value !== null) return value;
      await deps.sleep(deps.pollMs);
    }
    return null;
  };
  return {
    name: "threads",
    skipReason: async () => {
      if (!deps.hasProviderCredential()) return "no CLAUDE_CODE_OAUTH_TOKEN for the agent of the throwaway T3 server";
      return host.skipReason();
    },
    run: async () => {
      const server = await host.acquire();
      const cli = deps.cliFor(server.baseDir);
      const dir = mkdtempSync(join(tmpdir(), "cf-threads-scene-"));
      workDirs.push(dir);
      const project = join(dir, "project");
      mkdirSync(project);
      const pidFile = join(dir, "pid");
      const added = await cli.addProject(project);
      if (!added.ok) throw new Error(`add project: ${added.reason}`);
      const started = await cli.startThread({ project, title: "threads scene", message: brief(pidFile), model: MODEL });
      if (!started.ok) throw new Error(`start thread: ${started.reason}`);
      const waiting = await poll(WAIT_TRIES, async () => {
        const shown = await cli.showThread(started.threadId, 0);
        return shown.ok && shown.thread.status === "waiting" && existsSync(pidFile) ? Number(readFileSync(pidFile, "utf8").trim()) : null;
      });
      if (waiting === null) {
        const last = await cli.showThread(started.threadId, 2);
        const said = last.ok ? `status ${last.thread.status}, last messages: ${last.thread.messages.map((m) => `${m.role}: ${m.text}`).join(" | ").slice(0, 400)}` : last.reason;
        throw new Error(`thread ${started.threadId} never reached waiting with a background process (${said})`);
      }
      if (!deps.isProcessAlive(waiting)) throw new Error(`the background process ${waiting} of the waiting thread is not running`);
      const ended = await createThreadEnder({ baseDir: server.baseDir, log: deps.log }).endThread(started.threadId, "contract.live threads scene");
      if (ended.kind !== "ended") throw new Error(`the port answered ${JSON.stringify(ended)} for a waiting thread`);
      const stopped = await poll(END_TRIES, async () => {
        const shown = await cli.showThread(started.threadId, 0);
        return shown.ok && shown.thread.status !== "waiting" && shown.thread.status !== "running" && !deps.isProcessAlive(waiting) ? shown.thread.status : null;
      });
      if (stopped === null) throw new Error(`after the port ended thread ${started.threadId} it is still in its turn or its process ${waiting} still runs`);
      deps.log(`threads: thread ${started.threadId} was waiting with process ${waiting}; the port ended it, T3 reports ${stopped}, the process is gone`);
    },
    cleanup: async () => {
      await host.stop();
      for (const dir of workDirs.splice(0)) rmSync(dir, { recursive: true, force: true });
    },
  };
};
