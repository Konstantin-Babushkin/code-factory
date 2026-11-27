// What the live scenes that run a probe workflow on a throwaway T3 server share (engine-scene.ts, pr-effects-probe.ts):
// putting the probe file and the tree's `lib/` into the server's workflows folder, starting a run of it and waiting
// until the run is settled.
import { copyFileSync, symlinkSync } from "node:fs";
import { basename } from "node:path";

import type { RunResult, T3CliPort } from "../../workflows/lib/ports/t3cli.ts";
import type { ThrowawayServer } from "./throwaway-t3.ts";

export type ShownRun = Extract<RunResult, { readonly ok: true }>;

export type ProbeRunDeps = {
  readonly now: () => number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly pollMs: number;
  // How long the server may take to load the probe, and the run to settle.
  readonly loadTimeoutMs: number;
  readonly runTimeoutMs: number;
};

const OPEN_STATUSES: ReadonlyArray<string> = ["running", "waiting"];

export const isSettled = (status: string): boolean => !OPEN_STATUSES.includes(status);

const failReason = (what: string, result: Extract<RunResult, { readonly ok: false }>): Error => new Error(`${what}: ${result.reason}`);

// `./lib` next to the copy is a symlink to the tree under test, as the probe files expect.
export const loadProbe = (server: ThrowawayServer, probeFile: string, libDir: string): void => {
  copyFileSync(probeFile, `${server.workflowsDir}/${basename(probeFile)}`);
  symlinkSync(libDir, `${server.workflowsDir}/lib`);
};

// A server that has not loaded the file yet refuses the start: asked again until the load timeout.
export const startProbe = async (deps: ProbeRunDeps, cli: T3CliPort, workflow: string, key: string, input: object): Promise<ShownRun> => {
  const started = deps.now();
  for (;;) {
    const result = await cli.startRun(workflow, key, input);
    if (result.ok) return result;
    if (deps.now() - started >= deps.loadTimeoutMs) throw failReason(`the throwaway server never ran ${workflow}`, result);
    await deps.sleep(deps.pollMs);
  }
};

const pollUntil = async (deps: ProbeRunDeps, cli: T3CliPort, first: ShownRun, isDone: (status: string) => boolean): Promise<ShownRun> => {
  const started = deps.now();
  let shown = first;
  while (!isDone(shown.run.status)) {
    if (deps.now() - started >= deps.runTimeoutMs) throw new Error(`run ${shown.run.runId} is still ${shown.run.status} (${shown.run.detail ?? "no detail"}) after ${deps.runTimeoutMs} ms`);
    await deps.sleep(deps.pollMs);
    const again = await cli.showRun(shown.run.runId);
    if (!again.ok) throw failReason(`show run ${shown.run.runId}`, again);
    shown = again;
  }
  return shown;
};

export const settle = (deps: ProbeRunDeps, cli: T3CliPort, first: ShownRun): Promise<ShownRun> => pollUntil(deps, cli, first, isSettled);

// Until the run is blocked on a wait, or ended without ever being: the caller tells which from the status.
export const awaitWaiting = (deps: ProbeRunDeps, cli: T3CliPort, first: ShownRun): Promise<ShownRun> =>
  pollUntil(deps, cli, first, (status) => status === "waiting" || isSettled(status));

export const runProbe = async (deps: ProbeRunDeps, cli: T3CliPort, workflow: string, key: string, input: object): Promise<ShownRun> =>
  settle(deps, cli, await startProbe(deps, cli, workflow, key, input));

export type ProbeHostDeps = {
  // The live t3: only decides whether this host can run a probe at all.
  readonly t3cli: T3CliPort;
  readonly startServer: () => Promise<ThrowawayServer>;
};

export type ProbeHost = {
  // null: this host can run a probe. A text: why not (no t3, or no second server that comes up).
  readonly skipReason: () => Promise<string | null>;
  // The server `skipReason` started, else a new one.
  readonly acquire: () => Promise<ThrowawayServer>;
  readonly stop: () => Promise<void>;
};

// The server is started by `skipReason`, not by the scene's run: a host that cannot run a second server skips the scene
// like one without t3. A later attempt, after `stop`, starts its own.
export const probeHost = (deps: ProbeHostDeps): ProbeHost => {
  let server: ThrowawayServer | null = null;
  return {
    skipReason: async () => {
      const listed = await deps.t3cli.listRuns();
      if (!listed.ok && listed.reason.startsWith("cannot run t3")) return `no t3 CLI on this host (${listed.reason})`;
      try {
        server = await deps.startServer();
        return null;
      } catch (error) {
        return `this host cannot run a second T3 server (${error instanceof Error ? error.message : String(error)})`;
      }
    },
    acquire: async () => (server ??= await deps.startServer()),
    stop: async () => {
      const running = server;
      server = null;
      await running?.stop();
    },
  };
};
