// The PR probe of the `github` live scene (tests/live/pr-effects-probe.ts) without a T3 server: what counts as a good run
// of `T3.pullRequests.act` and `wait`, what the probe does with a bad one, and when the scene runs it at all.
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import type { GhRun } from "../workflows/lib/ports/github.ts";
import type { ProjectResult, RunResult, RunsResult, T3CliPort, T3Run, T3Step } from "../workflows/lib/ports/t3cli.ts";
import { createPrEffectsProbe, judgePrRun, PR_PROBE_WORKFLOW, type PrEffectsProbe, type PrProbeAction } from "./live/pr-effects-probe.ts";
import { githubScene, type LiveEnv } from "./live/scenes.ts";
import type { ThrowawayServer } from "./live/throwaway-t3.ts";
import { FakeHost } from "./fakes/host.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);

type Shown = Extract<RunResult, { readonly ok: true }>;

const URL = "https://github.com/acme/smoke/pull/7";
const RUN: T3Run = {
  runId: "r1", workflow: PR_PROBE_WORKFLOW, version: 1, title: "cf-pr-probe k", status: "completed", detail: null,
  startedAt: "2026-11-27T16:00:00.000Z", endedAt: "2026-11-27T16:00:03.000Z",
};
const stepOf = (action: PrProbeAction, status = "completed"): T3Step => ({ name: action, kind: action === "checks" ? "wait" : "step", status, attempts: 1, threadId: null });
const shown = (action: PrProbeAction, over: Partial<Shown> = {}): Shown => ({
  ok: true, run: RUN, steps: [stepOf(action)], result: {
    action, standing: action === "checks" ? { state: "merged", checks: "none" } : null,
    ...(action === "refused-merge" ? { refusal: { outcome: "failed", reason: "Pull request is already merged" } } : {}),
  }, ...over,
});

describe("judgePrRun: what the real runtime must have done with act and wait", () => {
  const cases: ReadonlyArray<{ readonly name: string; readonly action: PrProbeAction; readonly run: Shown; readonly problem: RegExp | null }> = [
    { name: "a completed ready run with its one step and no standing is good", action: "ready", run: shown("ready"), problem: null },
    { name: "a completed merge run is good", action: "merge", run: shown("merge"), problem: null },
    { name: "a completed checks run with a state and checks is good", action: "checks", run: shown("checks"), problem: null },
    { name: "a run that paused on its step is a problem and names the status and what T3 said", action: "merge", run: shown("merge", { run: { ...RUN, status: "paused", detail: "refused" }, steps: [stepOf("merge", "failed")], result: null }), problem: /ended paused \(refused\)/ },
    { name: "a step that did not complete is a problem", action: "ready", run: shown("ready", { steps: [stepOf("ready", "failed")] }), problem: /step ready is failed/ },
    { name: "a run with another step than the action is a problem", action: "merge", run: shown("merge", { steps: [stepOf("ready")] }), problem: /steps ready:step, expected merge:step/ },
    { name: "a run without any step is a problem", action: "ready", run: shown("ready", { steps: [] }), problem: /steps none, expected ready:step/ },
    { name: "a wait that is a step instead of a wait is a problem", action: "checks", run: shown("checks", { steps: [{ ...stepOf("checks"), kind: "step" }] }), problem: /steps checks:step, expected checks:wait/ },
    { name: "a wait that timed out says what a null standing means", action: "checks", run: shown("checks", { result: { action: "checks", standing: null } }), problem: /result\.standing is null, expected a state and checks \(null is a timeout/ },
    { name: "a standing without checks is a problem", action: "checks", run: shown("checks", { result: { action: "checks", standing: { state: "merged" } } }), problem: /result\.standing is \{"state":"merged"\}/ },
    { name: "an act that returned a standing is a problem", action: "ready", run: shown("ready", { result: { action: "ready", standing: { state: "open", checks: "none" } } }), problem: /result\.standing is .*expected null/ },
    { name: "a refused merge caught inside the step is a good run", action: "refused-merge", run: shown("refused-merge", { result: { action: "refused-merge", standing: null, refusal: { outcome: "failed", reason: "Pull request is already merged" } } }), problem: null },
    { name: "a refused merge that the step did not catch as a value is a problem", action: "refused-merge", run: shown("refused-merge", { result: { action: "refused-merge", standing: null, refusal: { outcome: "done", reason: "" } } }), problem: /result\.refusal\.outcome is "done", expected "failed"/ },
    { name: "a refusal without GitHub's text is a problem", action: "refused-merge", run: shown("refused-merge", { result: { action: "refused-merge", standing: null, refusal: { outcome: "failed", reason: "" } } }), problem: /result\.refusal\.reason is "", expected GitHub's refusal text/ },
    { name: "a result of another action is a problem", action: "merge", run: shown("merge", { result: { action: "ready", standing: null } }), problem: /result\.action is "ready", expected "merge"/ },
  ];
  for (const c of cases) {
    test(c.name, () => {
      const problems = judgePrRun(c.action, c.run);
      if (c.problem === null) assert.deepEqual(problems, []);
      else assert.ok(problems.some((p) => c.problem?.test(p)), problems.join(" | "));
    });
  }
});

type Probe = { readonly probe: PrEffectsProbe; readonly calls: string[]; readonly stops: string[]; readonly started: string[]; readonly projects: string[]; readonly workflows: string[] };

// A T3 CLI whose `startRun` settles at once with what `answer` says about the run.
const probeFor = (answer: (action: PrProbeAction) => RunResult, over: { readonly addProject?: ProjectResult; readonly noT3?: boolean } = {}): Probe => {
  const calls: string[] = [];
  const stops: string[] = [];
  const started: string[] = [];
  const projects: string[] = [];
  const workflows: string[] = [];
  const cli: T3CliPort = {
    listRuns: async (): Promise<RunsResult> => (over.noT3 ? { ok: false, reason: "cannot run t3: spawn t3 ENOENT" } : { ok: true, runs: [] }),
    openQuestions: async () => ({ ok: true, questions: [] }),
    showRun: async () => ({ ok: false, reason: "unused" }),
    startRun: async (workflow, key, input) => {
      const { action } = input as { action: PrProbeAction };
      calls.push(`start ${workflow} ${key} ${JSON.stringify(input)}`);
      return answer(action);
    },
    addProject: async (path) => { projects.push(path); return over.addProject ?? { ok: true }; },
    signalChannel: async () => ({ ok: true }),
    startThread: async () => ({ ok: false, reason: "unused" }),
    showThread: async () => ({ ok: false, reason: "unused", isMissing: false }),
    sendThread: async () => ({ ok: false, reason: "unused" }),
    withdrawQuestion: async () => ({ ok: false, reason: "unused" }),
  };
  let clock = 0;
  const probe = createPrEffectsProbe({
    t3cli: cli, cliFor: () => cli, libDir: makeTempDir("cf-pr-probe-lib-"), project: "/factory/repos/smoke", now: () => clock, sleep: async (ms) => { clock += ms; }, pollMs: 100,
    loadTimeoutMs: 1000, runTimeoutMs: 1000, log: () => {},
    startServer: async (): Promise<ThrowawayServer> => {
      const baseDir = makeTempDir("cf-pr-probe-base-");
      const workflowsDir = join(baseDir, "workflows");
      mkdirSync(workflowsDir);
      workflows.push(workflowsDir);
      started.push(baseDir);
      return { baseDir, workflowsDir, restart: async () => {}, stop: async () => { stops.push(baseDir); } };
    },
  });
  return { probe, calls, stops, started, projects, workflows };
};

describe("the PR probe", () => {
  test("each call runs the probe workflow once with the PR, the action and the merge method, on a server that has the probe file, the lib link and the project", async () => {
    const made = probeFor((action) => shown(action));
    await made.probe.ready(URL);
    await made.probe.merge(URL, "squash");
    const standing = await made.probe.checks(URL);
    assert.deepEqual(standing, { state: "merged", checks: "none" });
    assert.equal(await made.probe.refusedMerge(URL, "squash"), "Pull request is already merged");
    assert.equal(made.calls.length, 4);
    assert.match(made.calls[0]!, new RegExp(`^start ${PR_PROBE_WORKFLOW} pr-probe-ready-\\d+-1 `));
    assert.deepEqual(made.calls.map((c) => JSON.parse(c.slice(c.indexOf("{")))), [
      { project: "/factory/repos/smoke", url: URL, action: "ready", mergeMethod: "" },
      { project: "/factory/repos/smoke", url: URL, action: "merge", mergeMethod: "squash" },
      { project: "/factory/repos/smoke", url: URL, action: "checks", mergeMethod: "" },
      { project: "/factory/repos/smoke", url: URL, action: "refused-merge", mergeMethod: "squash" },
    ]);
    assert.equal(new Set(made.calls.map((c) => c.split(" ")[2])).size, 4, "every run has a key of its own");
    assert.ok(existsSync(join(made.workflows[0]!, "pr-probe.ts")));
    assert.ok(existsSync(join(made.workflows[0]!, "lib")));
    assert.equal(made.started.length, 1, "one server for all the calls");
    assert.deepEqual(made.projects, ["/factory/repos/smoke"], "the project is added once");
  });

  test("a run that did not do its step fails the call, naming the T3 call and what was wrong", async () => {
    const made = probeFor((action) => shown(action, { run: { ...RUN, status: "paused", detail: "merge refused" }, steps: [stepOf(action, "failed")], result: null }));
    await assert.rejects(made.probe.merge(URL, "squash"), /T3\.pullRequests\.act \(merge\) on the real T3 runtime: run r1 ended paused \(merge refused\)/);
    await assert.rejects(made.probe.checks(URL), /T3\.pullRequests\.wait \(checks\) on the real T3 runtime/);
  });

  test("a wait that timed out is not a standing", async () => {
    const made = probeFor((action) => shown(action, { result: { action, standing: null } }));
    await assert.rejects(made.probe.checks(URL), /result\.standing is null/);
  });

  test("a server that refuses the project fails the call and the reason is kept", async () => {
    const made = probeFor((action) => shown(action), { addProject: { ok: false, reason: "exit 1: not a git repository" } });
    await assert.rejects(made.probe.ready(URL), /adding \/factory\/repos\/smoke to the throwaway T3 server: exit 1: not a git repository/);
    assert.deepEqual(made.calls, []);
  });

  test("stop stops the server once, and a call after it starts and prepares a server of its own", async () => {
    const made = probeFor((action) => shown(action));
    await made.probe.ready(URL);
    await made.probe.stop();
    await made.probe.stop();
    assert.equal(made.stops.length, 1);
    await made.probe.ready(URL);
    assert.equal(made.started.length, 2);
    assert.deepEqual(made.projects, ["/factory/repos/smoke", "/factory/repos/smoke"]);
  });

  test("a host without t3 is skipped with the reason", async () => {
    const made = probeFor((action) => shown(action), { noT3: true });
    assert.match((await made.probe.skipReason()) ?? "", /^no t3 CLI on this host \(cannot run t3/);
    assert.deepEqual(made.started, []);
  });
});

describe("the github scene around the probe", () => {
  const SMOKE_CONFIG = `{"project":"/factory/repos/smoke","baseRef":"main"}`;
  const ghOk = async (): Promise<GhRun> => ({ code: 0, stdout: "", stderr: "" });
  const sceneOf = (opts: { readonly config?: boolean; readonly gh?: () => Promise<GhRun>; readonly probeSkip?: string | null }) => {
    const host = new FakeHost();
    if (opts.config !== false) host.writeFile("/cfg/repos/code-factory-smoke.json", SMOKE_CONFIG);
    else host.writeFile("/cfg/repos/other.json", SMOKE_CONFIG);
    const env: LiveEnv = { configDir: "/cfg", t3Dir: "/t3", host: host.port, now: () => 0, log: () => {} };
    const asked: string[] = [];
    const stops: string[] = [];
    const probe: PrEffectsProbe = {
      skipReason: async () => opts.probeSkip ?? null, stop: async () => { stops.push("stop"); },
      ready: async () => { throw new Error("unused"); }, merge: async () => { throw new Error("unused"); }, refusedMerge: async () => { throw new Error("unused"); }, checks: async () => { throw new Error("unused"); },
    };
    return { scene: githubScene(env, opts.gh ?? ghOk, (project) => { asked.push(project); return probe; }), asked, stops };
  };

  test("it is skipped without the smoke repo config, before any probe is built", async () => {
    const made = sceneOf({ config: false });
    assert.match((await made.scene.skipReason()) ?? "", /no code-factory-smoke repo config in \/cfg\/repos/);
    assert.deepEqual(made.asked, []);
  });

  test("it is skipped when gh is not authenticated, before any probe is built", async () => {
    const made = sceneOf({ gh: async () => ({ code: 1, stdout: "", stderr: "not logged in" }) });
    assert.equal(await made.scene.skipReason(), "gh is not authenticated (no GitHub token)");
    assert.deepEqual(made.asked, []);
  });

  test("it is skipped with the probe's reason when this host cannot run a second T3 server", async () => {
    const made = sceneOf({ probeSkip: "this host cannot run a second T3 server (no port)" });
    assert.equal(await made.scene.skipReason(), "this host cannot run a second T3 server (no port)");
    assert.deepEqual(made.asked, ["/factory/repos/smoke"]);
  });

  test("a host that has everything is not skipped, and cleanup stops the probe's server", async () => {
    const made = sceneOf({});
    assert.equal(await made.scene.skipReason(), null);
    await made.scene.cleanup?.();
    assert.deepEqual(made.stops, ["stop"]);
  });
});
