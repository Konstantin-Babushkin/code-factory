// A second T3 server with its own data directory, for the live scenes that need a workflow file: a file written to the
// live ~/.t3/workflows reloads the loader and re-runs other runs' in-flight steps (docs/design/cf-ports.md section 4), a
// file in this server's `workflows/` touches nothing else. The same method recorded the T3.pullRequests.read probe
// (t3/tests/fixtures/t3/0.1.12/README.md). The server is stopped and its directory removed by `stop`, and by `start`
// itself when the server does not come up.
import { type ChildProcess, spawn } from "node:child_process";
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";

export type ServerProcess = { readonly stop: () => Promise<void> };

export type ThrowawayServerDeps = {
  // Where the data directory is made (the machine's temp directory in a live run).
  readonly tmpRoot: string;
  readonly spawnServer: (baseDir: string, port: number) => ServerProcess;
  readonly pickPort: () => Promise<number>;
  // True once `t3 ... --base-dir <baseDir>` reaches the new server.
  readonly isReady: (baseDir: string) => Promise<boolean>;
  readonly sleep: (ms: number) => Promise<void>;
  readonly readyTimeoutMs: number;
  readonly pollMs: number;
  // Nothing asks the server before this has passed: a `t3` CLI that reaches the data directory before the server has taken
  // its ownership lock takes the lock itself, and the server then exits on it (seen in about 1 start of 6 with an immediate poll).
  readonly graceMs: number;
  readonly log: (line: string) => void;
};

// What the server printed; a server with its output on /dev/null was seen not to come up, and a failure needs its words.
const SERVER_LOG = "serve.log";
const LOG_TAIL_CHARS = 600;
const logTail = (baseDir: string): string => {
  const file = join(baseDir, SERVER_LOG);
  return existsSync(file) ? readFileSync(file, "utf8").trim().slice(-LOG_TAIL_CHARS) : "";
};

export type ThrowawayServer = {
  readonly baseDir: string;
  // Where the server loads workflow files from.
  readonly workflowsDir: string;
  // Stops the server process and starts it again on the same data directory and port, and returns once it answers: what a restart of T3 does to the runs journaled in that directory.
  readonly restart: () => Promise<void>;
  readonly stop: () => Promise<void>;
};

export const startThrowawayServer = async (deps: ThrowawayServerDeps): Promise<ThrowawayServer> => {
  const baseDir = mkdtempSync(join(deps.tmpRoot, "cf-throwaway-t3-"));
  const workflowsDir = join(baseDir, "workflows");
  let server: ServerProcess | null = null;
  let port = 0;
  const stopProcess = async (): Promise<void> => {
    const running = server;
    server = null;
    await running?.stop();
  };
  const stop = async (): Promise<void> => {
    try {
      await stopProcess();
    } finally {
      rmSync(baseDir, { recursive: true, force: true });
    }
  };
  const bringUp = async (): Promise<void> => {
    server = deps.spawnServer(baseDir, port);
    deps.log(`throwaway T3 server: ${baseDir} on port ${port}`);
    if (deps.graceMs > 0) await deps.sleep(deps.graceMs);
    for (let waited = 0; !(await deps.isReady(baseDir)); waited += deps.pollMs) {
      if (waited >= deps.readyTimeoutMs) throw new Error(`the throwaway T3 server did not answer within ${deps.readyTimeoutMs} ms; its output ends: ${logTail(baseDir)}`);
      await deps.sleep(deps.pollMs);
    }
  };
  try {
    mkdirSync(workflowsDir);
    mkdirSync(join(baseDir, "userdata"));
    writeFileSync(join(baseDir, "userdata", "settings.json"), JSON.stringify({ workflowsEnabled: true }));
    port = await deps.pickPort();
    await bringUp();
  } catch (error) {
    await stop();
    throw error;
  }
  const restart = async (): Promise<void> => {
    await stopProcess();
    try {
      await bringUp();
    } catch (error) {
      await stopProcess();
      throw error;
    }
  };
  return { baseDir, workflowsDir, restart, stop };
};

const STOP_GRACE_MS = 10_000;

// The `t3` on PATH starts the real server as a child: signal the whole process group.
export const spawnT3Server = (baseDir: string, port: number): ServerProcess => {
  const output = openSync(join(baseDir, SERVER_LOG), "a");
  const child: ChildProcess = spawn("t3", ["serve", "--base-dir", baseDir, "--port", String(port), "--no-browser"], { stdio: ["ignore", output, output], detached: true });
  closeSync(output);
  const exited = new Promise<void>((resolve) => child.once("exit", () => resolve()));
  const signal = (name: NodeJS.Signals): void => {
    try {
      if (child.pid !== undefined) process.kill(-child.pid, name);
    } catch {
      // the group is already gone
    }
  };
  return {
    stop: async () => {
      if (child.exitCode !== null || child.signalCode !== null) return;
      signal("SIGTERM");
      const timer = setTimeout(() => signal("SIGKILL"), STOP_GRACE_MS);
      await exited;
      clearTimeout(timer);
    },
  };
};

export const pickFreePort = (): Promise<number> =>
  new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      const port = typeof address === "object" && address !== null ? address.port : 0;
      probe.close(() => resolve(port));
    });
  });
