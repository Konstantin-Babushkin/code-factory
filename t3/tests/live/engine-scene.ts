// The `engine` scene of `make contract.live`: the engine adapter (lib/ports/engine-t3.ts) inside a real workflow run.
// The fake of the T3 globals shows the adapter's mappings, not what the real Effect runtime and T3 do with its
// generators and argument shapes, and the T3 globals exist only inside a run. So the scene starts a throwaway T3 server
// (throwaway-t3.ts), gives it the probe workflow (engine-probe.ts) and judges the run's steps and result. A second run
// is stopped under its wait: the server restarts on the same data directory and the replay must run no step twice.
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";

import type { T3CliPort, T3Step } from "../../workflows/lib/ports/t3cli.ts";
import { awaitWaiting, isSettled, loadProbe, probeHost, runProbe, settle, startProbe, type ProbeHostDeps, type ProbeRunDeps, type ShownRun } from "./probe-run.ts";
import type { ThrowawayServer } from "./throwaway-t3.ts";
import type { Scene } from "./runner.ts";

export const PROBE_WORKFLOW = "cf-engine-probe";
const PROBE_FILE = fileURLToPath(new URL("./engine-probe.ts", import.meta.url));

const EXPECTED_STEPS: ReadonlyArray<string> = ["sum", "store", "refuses", "nobody-signals", "signal", "runs", "saying", "saying-effect"];
const EXPECTED_RESULT: Readonly<Record<string, unknown>> = {
  sum: 42,
  store: { first: null, afterSet: 1, updated: 2, afterUpdate: 2 },
  refused: { outcome: "failed", reason: "refused on purpose" },
  woken: false,
  signalled: 0,
  own: { listed: true, tags: ["engine-probe"] },
  saying: 7,
  sayingEffect: 8,
};

export const RESTART_PROBE_WORKFLOW = "cf-engine-restart-probe";
const RESTART_EXPECTED_STEPS: ReadonlyArray<string> = ["first", "tried", "written", "hold", "after"];
// Every step before the wait ran once, in the process that stopped, the journal still says so after the restart, and the store write of `written` (set 10, update +1) is still there once.
const RESTART_EXPECTED_RESULT: Readonly<Record<string, unknown>> = {
  first: 1,
  tried: { outcome: "done", value: 1 },
  written: 11,
  woken: true,
  executed: { first: 1, tried: 1, written: 1, value: 11 },
};

export { isSettled };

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

const restartStepProblems = (steps: ReadonlyArray<T3Step>): ReadonlyArray<string> => {
  const names = steps.map((s) => s.name);
  const order = names.join(",") === RESTART_EXPECTED_STEPS.join(",") ? [] : [`steps ${names.join(",")}, expected ${RESTART_EXPECTED_STEPS.join(",")}`];
  return [...order, ...steps.filter((s) => s.status !== "completed" || s.attempts !== 1).map((s) => `step ${s.name} is ${s.status} after ${s.attempts} attempts`)];
};

// What is wrong with the restart probe run once settled; empty when the replay after the server restart ran no step twice and the wait woke on the signal.
export const judgeRestartProbe = (shown: ShownRun): ReadonlyArray<string> => {
  const { run } = shown;
  if (run.status !== "completed") return [`run ${run.runId} ended ${run.status}${run.detail === null ? "" : ` (${run.detail})`}`, ...restartStepProblems(shown.steps)];
  const result = asRecord(shown.result);
  const wrong = Object.entries(RESTART_EXPECTED_RESULT)
    .filter(([key, expected]) => !isDeepStrictEqual(result[key], expected))
    .map(([key, expected]) => `result.${key} is ${JSON.stringify(result[key])}, expected ${JSON.stringify(expected)}`);
  return [...restartStepProblems(shown.steps), ...wrong];
};

export type EngineSceneDeps = ProbeRunDeps & ProbeHostDeps & {
  readonly cliFor: (baseDir: string) => T3CliPort;
  // The `workflows/lib` of the tree under test.
  readonly libDir: string;
  readonly log: (line: string) => void;
};

// The run is journaled while it waits, the server is restarted under it, and only then does the signal come.
const restartUnderWait = async (deps: EngineSceneDeps, server: ThrowawayServer, cli: T3CliPort, stamp: string): Promise<ShownRun> => {
  const channel = `engine-restart-${stamp}`;
  const started = await startProbe(deps, cli, RESTART_PROBE_WORKFLOW, `engine-restart-probe-${stamp}`, { channel });
  const holding = await awaitWaiting(deps, cli, started);
  if (holding.run.status !== "waiting") return holding;
  await server.restart();
  const signalled = await cli.signalChannel(RESTART_PROBE_WORKFLOW, channel);
  if (!signalled.ok) throw new Error(`signal ${channel} after the restart: ${signalled.reason}`);
  return settle(deps, cli, holding);
};

export const engineScene = (deps: EngineSceneDeps): Scene => {
  const host = probeHost(deps);
  return {
    name: "engine",
    skipReason: host.skipReason,
    run: async () => {
      try {
        const server = await host.acquire();
        loadProbe(server, PROBE_FILE, deps.libDir);
        const cli = deps.cliFor(server.baseDir);
        const stamp = String(deps.now());
        const settled = await runProbe(deps, cli, PROBE_WORKFLOW, `engine-probe-${stamp}`, { channel: `engine-probe-never-${stamp}` });
        const problems = judgeProbe(settled);
        if (problems.length > 0) throw new Error(`the engine adapter on the real T3 runtime: ${problems.join("; ")}`);
        deps.log(`engine: run ${settled.run.runId} completed through ${settled.steps.length} steps, result ${JSON.stringify(settled.result)}`);
        const restarted = await restartUnderWait(deps, server, cli, stamp);
        const restartProblems = judgeRestartProbe(restarted);
        if (restartProblems.length > 0) throw new Error(`the engine adapter across a restart of the T3 server: ${restartProblems.join("; ")}`);
        deps.log(`engine: run ${restarted.run.runId} completed after the server restarted under its wait, result ${JSON.stringify(restarted.result)}`);
      } finally {
        await host.stop();
      }
    },
    cleanup: host.stop,
  };
};
