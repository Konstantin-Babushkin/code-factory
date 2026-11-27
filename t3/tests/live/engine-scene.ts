// The `engine` scene of `make contract.live`: the engine adapter (lib/ports/engine-t3.ts) inside a real workflow run.
// The fake of the T3 globals shows the adapter's mappings, not what the real Effect runtime and T3 do with its
// generators and argument shapes, and the T3 globals exist only inside a run. So the scene starts a throwaway T3 server
// (throwaway-t3.ts), gives it the probe workflow (engine-probe.ts) and judges the run's steps and result.
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";

import type { T3CliPort, T3Step } from "../../workflows/lib/ports/t3cli.ts";
import { isSettled, loadProbe, probeHost, runProbe, type ProbeHostDeps, type ProbeRunDeps, type ShownRun } from "./probe-run.ts";
import type { Scene } from "./runner.ts";

export const PROBE_WORKFLOW = "cf-engine-probe";
const PROBE_FILE = fileURLToPath(new URL("./engine-probe.ts", import.meta.url));

const EXPECTED_STEPS: ReadonlyArray<string> = ["sum", "store", "refuses", "nobody-signals", "signal", "runs"];
const EXPECTED_RESULT: Readonly<Record<string, unknown>> = {
  sum: 42,
  store: { first: null, afterSet: 1, updated: 2, afterUpdate: 2 },
  refused: { outcome: "failed", reason: "refused on purpose" },
  woken: false,
  signalled: 0,
  own: { listed: true, tags: ["engine-probe"] },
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

export type EngineSceneDeps = ProbeRunDeps & ProbeHostDeps & {
  readonly cliFor: (baseDir: string) => T3CliPort;
  // The `workflows/lib` of the tree under test.
  readonly libDir: string;
  readonly log: (line: string) => void;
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
      } finally {
        await host.stop();
      }
    },
    cleanup: host.stop,
  };
};
