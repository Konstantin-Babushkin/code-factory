// The `engine` scene of `make contract.live`: the engine adapter (lib/ports/engine-t3.ts) inside a real workflow run.
// The fake of the T3 globals shows the adapter's mappings, not what the real Effect runtime and T3 do with its
// generators and argument shapes, and the T3 globals exist only inside a run. So the scene starts a throwaway T3 server
// (throwaway-t3.ts), gives it the probe workflow (engine-probe.ts) and judges the run's steps and result.
import { copyFileSync, symlinkSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";

import type { RunResult, T3CliPort, T3Step } from "../../workflows/lib/ports/t3cli.ts";
import type { Scene } from "./runner.ts";
import type { ThrowawayServer } from "./throwaway-t3.ts";

export const PROBE_WORKFLOW = "cf-engine-probe";
const PROBE_FILE = fileURLToPath(new URL("./engine-probe.ts", import.meta.url));
const OPEN_STATUSES: ReadonlyArray<string> = ["running", "waiting"];

const EXPECTED_STEPS: ReadonlyArray<string> = ["sum", "store", "refuses", "nobody-signals", "signal", "runs"];
const EXPECTED_RESULT: Readonly<Record<string, unknown>> = {
  sum: 42,
  store: { first: null, afterSet: 1, updated: 2, afterUpdate: 2 },
  refused: { outcome: "failed", reason: "refused on purpose" },
  woken: false,
  signalled: 0,
  own: { listed: true, tags: ["engine-probe"] },
};

type ShownRun = Extract<RunResult, { readonly ok: true }>;

export const isSettled = (status: string): boolean => !OPEN_STATUSES.includes(status);

const asRecord = (value: unknown): Readonly<Record<string, unknown>> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Readonly<Record<string, unknown>>) : {};

const stepProblems = (steps: ReadonlyArray<T3Step>): ReadonlyArray<string> => {
  const names = steps.map((s) => s.name);
  const order = names.join(",") === EXPECTED_STEPS.join(",") ? [] : [`steps ${names.join(",")}, expected ${EXPECTED_STEPS.join(",")}`];
  return [...order, ...steps.filter((s) => s.status !== "completed").map((s) => `step ${s.name} is ${s.status}`)];
};

// What is wrong with a settled probe run; empty when the real runtime did with the adapter what the port promises.
export const judgeProbe = (shown: ShownRun): ReadonlyArray<string> => {
  const { run } = shown;
  if (run.status !== "completed") return [`run ${run.runId} ended ${run.status}${run.detail === null ? "" : ` (${run.detail})`}`, ...stepProblems(shown.steps)];
  const result = asRecord(shown.result);
  const wrong = Object.entries(EXPECTED_RESULT)
    .filter(([key, expected]) => !isDeepStrictEqual(result[key], expected))
    .map(([key, expected]) => `result.${key} is ${JSON.stringify(result[key])}, expected ${JSON.stringify(expected)}`);
  const title = run.title === "engine probe" ? [] : [`run title is ${JSON.stringify(run.title)}, expected "engine probe"`];
  return [...stepProblems(shown.steps), ...wrong, ...title];
};

export type EngineSceneDeps = {
  // The live t3: only decides whether this host can run the scene.
  readonly t3cli: T3CliPort;
  readonly startServer: () => Promise<ThrowawayServer>;
  readonly cliFor: (baseDir: string) => T3CliPort;
  // The `workflows/lib` of the tree under test.
  readonly libDir: string;
  readonly now: () => number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly pollMs: number;
  // How long the server may take to load the probe, and the run to settle.
  readonly loadTimeoutMs: number;
  readonly runTimeoutMs: number;
  readonly log: (line: string) => void;
};

const failReason = (what: string, result: Extract<RunResult, { readonly ok: false }>): Error => new Error(`${what}: ${result.reason}`);

export const engineScene = (deps: EngineSceneDeps): Scene => {
  let server: ThrowawayServer | null = null;

  const start = async (cli: T3CliPort, key: string, channel: string): Promise<ShownRun> => {
    const started = deps.now();
    for (;;) {
      const result = await cli.startRun(PROBE_WORKFLOW, key, { channel });
      if (result.ok) return result;
      if (deps.now() - started >= deps.loadTimeoutMs) throw failReason(`the throwaway server never ran ${PROBE_WORKFLOW}`, result);
      await deps.sleep(deps.pollMs);
    }
  };

  const settle = async (cli: T3CliPort, first: ShownRun): Promise<ShownRun> => {
    const started = deps.now();
    let shown = first;
    while (!isSettled(shown.run.status)) {
      if (deps.now() - started >= deps.runTimeoutMs) throw new Error(`run ${shown.run.runId} is still ${shown.run.status} (${shown.run.detail ?? "no detail"}) after ${deps.runTimeoutMs} ms`);
      await deps.sleep(deps.pollMs);
      const again = await cli.showRun(shown.run.runId);
      if (!again.ok) throw failReason(`show run ${shown.run.runId}`, again);
      shown = again;
    }
    return shown;
  };

  const stop = async (): Promise<void> => {
    const running = server;
    server = null;
    await running?.stop();
  };

  return {
    name: "engine",
    // The server is started here, not in `run`: a host that cannot run a second server skips the scene like one without t3.
    // `run` uses the server this left, and every later attempt starts its own.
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
    run: async () => {
      try {
        server ??= await deps.startServer();
        copyFileSync(PROBE_FILE, `${server.workflowsDir}/engine-probe.ts`);
        symlinkSync(deps.libDir, `${server.workflowsDir}/lib`);
        const cli = deps.cliFor(server.baseDir);
        const stamp = String(deps.now());
        const settled = await settle(cli, await start(cli, `engine-probe-${stamp}`, `engine-probe-never-${stamp}`));
        const problems = judgeProbe(settled);
        if (problems.length > 0) throw new Error(`the engine adapter on the real T3 runtime: ${problems.join("; ")}`);
        deps.log(`engine: run ${settled.run.runId} completed through ${settled.steps.length} steps, result ${JSON.stringify(settled.result)}`);
      } finally {
        await stop();
      }
    },
    cleanup: stop,
  };
};
