// `T3.pullRequests.act` and `.wait` for the `github` live scene (scenes.ts): they exist only inside a workflow run, and a
// probe written to the live ~/.t3/workflows would re-run other runs' in-flight steps. So each call here runs the probe
// workflow (pr-probe.ts) once on a throwaway second T3 server, in which the checkout of the repo is registered as a project
// (a server that does not know the project answers a wait with a timeout), and judges the run: it completed, did the
// one step it should and, for a wait, a standing came back.
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";

import type { T3CliPort, T3Step } from "../../workflows/lib/ports/t3cli.ts";
import { loadProbe, probeHost, runProbe, type ProbeHostDeps, type ProbeRunDeps, type ShownRun } from "./probe-run.ts";
import type { ThrowawayServer } from "./throwaway-t3.ts";

export const PR_PROBE_WORKFLOW = "cf-pr-probe";
const PR_PROBE_FILE = fileURLToPath(new URL("./pr-probe.ts", import.meta.url));

export type PrProbeAction = "ready" | "merge" | "checks" | "refused-merge";
export type PrStandingSeen = { readonly state: string; readonly checks: string };

export type PrActs = {
  readonly ready: (url: string) => Promise<void>;
  readonly merge: (url: string, mergeMethod: string) => Promise<void>;
  // A merge GitHub refuses (the PR is merged already), caught inside the step: GitHub's refusal text.
  readonly refusedMerge: (url: string, mergeMethod: string) => Promise<string>;
  // What `T3.pullRequests.wait(until: "checks")` returned; a timeout is a failure, not a value.
  readonly checks: (url: string) => Promise<PrStandingSeen>;
};

export type PrEffectsProbe = PrActs & {
  readonly skipReason: () => Promise<string | null>;
  readonly stop: () => Promise<void>;
};

export type PrEffectsProbeDeps = ProbeRunDeps & ProbeHostDeps & {
  readonly cliFor: (baseDir: string) => T3CliPort;
  // The `workflows/lib` of the tree under test.
  readonly libDir: string;
  // The local checkout of the repo whose PRs are probed.
  readonly project: string;
  readonly log: (line: string) => void;
};

const asRecord = (value: unknown): Readonly<Record<string, unknown>> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Readonly<Record<string, unknown>>) : {};

const standingOf = (shown: ShownRun): PrStandingSeen | null => {
  const standing = asRecord(asRecord(shown.result).standing);
  return typeof standing.state === "string" && typeof standing.checks === "string" ? { state: standing.state, checks: standing.checks } : null;
};

const expectedStep = (action: PrProbeAction): { readonly name: string; readonly kind: string } =>
  action === "checks" ? { name: "checks", kind: "wait" } : { name: action, kind: "step" };

const stepProblems = (action: PrProbeAction, steps: ReadonlyArray<T3Step>): ReadonlyArray<string> => {
  const expected = expectedStep(action);
  const seen = steps.map((s) => `${s.name}:${s.kind}`);
  const order = isDeepStrictEqual(seen, [`${expected.name}:${expected.kind}`]) ? [] : [`steps ${seen.join(",") || "none"}, expected ${expected.name}:${expected.kind}`];
  return [...order, ...steps.filter((s) => s.status !== "completed").map((s) => `step ${s.name} is ${s.status}`)];
};

const refusalOf = (shown: ShownRun): { readonly outcome: unknown; readonly reason: unknown } => {
  const refusal = asRecord(asRecord(shown.result).refusal);
  return { outcome: refusal.outcome, reason: refusal.reason };
};

const refusalProblems = (shown: ShownRun): ReadonlyArray<string> => {
  const { outcome, reason } = refusalOf(shown);
  const wrongOutcome = outcome === "failed" ? [] : [`result.refusal.outcome is ${JSON.stringify(outcome)}, expected "failed" (the refused act was not caught inside the step)`];
  const noReason = typeof reason === "string" && reason !== "" ? [] : [`result.refusal.reason is ${JSON.stringify(reason)}, expected GitHub's refusal text`];
  return [...wrongOutcome, ...noReason];
};

// What is wrong with a settled probe run; empty when the real runtime did with `act` or `wait` what the port promises.
export const judgePrRun = (action: PrProbeAction, shown: ShownRun): ReadonlyArray<string> => {
  const { run } = shown;
  if (run.status !== "completed") return [`run ${run.runId} ended ${run.status}${run.detail === null ? "" : ` (${run.detail})`}`, ...stepProblems(action, shown.steps)];
  const result = asRecord(shown.result);
  const wrongAction = result.action === action ? [] : [`result.action is ${JSON.stringify(result.action)}, expected ${JSON.stringify(action)}`];
  const standing = action === "checks"
    ? standingOf(shown) === null ? [`result.standing is ${JSON.stringify(result.standing)}, expected a state and checks (null is a timeout: the server does not know the project, or the PR is open and its checks never settled)`] : []
    : result.standing === null ? [] : [`result.standing is ${JSON.stringify(result.standing)}, expected null`];
  const refusal = action === "refused-merge" ? refusalProblems(shown) : [];
  return [...stepProblems(action, shown.steps), ...wrongAction, ...standing, ...refusal];
};

export const createPrEffectsProbe = (deps: PrEffectsProbeDeps): PrEffectsProbe => {
  const host = probeHost(deps);
  let prepared: ThrowawayServer | null = null;
  let runs = 0;

  const prepare = async (): Promise<T3CliPort> => {
    const server = await host.acquire();
    const cli = deps.cliFor(server.baseDir);
    if (prepared !== server) {
      loadProbe(server, PR_PROBE_FILE, deps.libDir);
      const added = await cli.addProject(deps.project);
      if (!added.ok) throw new Error(`adding ${deps.project} to the throwaway T3 server: ${added.reason}`);
      prepared = server;
    }
    return cli;
  };

  const run = async (action: PrProbeAction, url: string, mergeMethod: string): Promise<ShownRun> => {
    const cli = await prepare();
    runs += 1;
    const shown = await runProbe(deps, cli, PR_PROBE_WORKFLOW, `pr-probe-${action}-${deps.now()}-${runs}`, { project: deps.project, url, action, mergeMethod });
    const problems = judgePrRun(action, shown);
    if (problems.length > 0) throw new Error(`T3.pullRequests.${action === "checks" ? "wait" : "act"} (${action}) on the real T3 runtime: ${problems.join("; ")}`);
    deps.log(`github: T3.pullRequests ${action} of ${url}: run ${shown.run.runId} completed, result ${JSON.stringify(shown.result)}`);
    return shown;
  };

  return {
    skipReason: host.skipReason,
    stop: host.stop,
    ready: async (url) => void (await run("ready", url, "")),
    merge: async (url, mergeMethod) => void (await run("merge", url, mergeMethod)),
    refusedMerge: async (url, mergeMethod) => String(refusalOf(await run("refused-merge", url, mergeMethod)).reason),
    checks: async (url) => {
      const standing = standingOf(await run("checks", url, ""));
      if (standing === null) throw new Error(`T3.pullRequests.wait (checks) of ${url} gave no standing`);
      return standing;
    },
  };
};
