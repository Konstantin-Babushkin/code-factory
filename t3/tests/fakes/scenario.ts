// Runs the cf pipeline (cf@8 by default, cf@9 or cf@10 with `version`) on the fake engine and the fake world. A scenario is the repo config, what the agents,
// the people and the clock answer, and (optionally) a simulated restart; the result is what an outside observer
// sees: the run outcome, the pull requests, the journal, the store, what was asked.
import * as budget from "../../workflows/lib/budget.ts";
import { createPipeline, type Acceptance, type Cfg, type Handoff, type Plan, type Review, type Spec, type StepSchemas, type Task } from "../../workflows/lib/pipeline.ts";
import type { AgentTry, Answer, Thread } from "../../workflows/lib/ports/engine.ts";
import * as policy from "../../workflows/lib/policy.ts";
import type { LiveReport } from "../../workflows/lib/policy.ts";
import { createHost, PROMPTS_DIR } from "../../workflows/lib/ports/host.ts";
import { BLOCK, FakeClock, FakeEngine, type CrashPoint, type RunOutcome } from "./engine.ts";
import { FakeRunThreads } from "./threads.ts";
import { FakeWorld, type RuntimeWorld } from "./world.ts";

export const RUN_ID = "run:test0000000000000001";

export const baseConfig: Cfg = {
  project: "/repos/app",
  baseRef: "main",
  verifyCommand: "make verify",
  e2eCommand: null,
  implementer: { instanceId: "claudeAgent", model: "claude-sonnet-5-5" },
  reviewer: { instanceId: "claudeAgent", model: "claude-opus-5-5" },
  specGate: "auto",
  planGate: "none",
  autoGateMaxAmbiguity: 0.2,
  acceptance: true,
  maxVerifyFixes: 2,
  maxReviewRounds: 3,
  maxHumanRounds: 5,
  maxRunning: 3,
  wipReviewCap: 5,
  mergeMethod: "squash",
  yolo: false,
  postMerge: { command: null, timeoutMinutes: 30 },
  budgetUsd: { perTask: null, perDay: null },
};
export const yoloConfig: Cfg = { ...baseConfig, yolo: true };

export const spec = (over: Partial<Spec> = {}): Spec => ({
  goal: "Add the thing", acceptance: ["the thing works"], ambiguity: 0.1, questions: [], e2e: "waived: none", ...over,
});
export const plan = (over: Partial<Plan> = {}): Plan => ({ steps: ["do it"], files: ["a.ts"], risks: [], ambiguity: 0.1, ...over });
export const approve: Review = { verdict: "approve", goalMet: true, issues: [] };
export const changes = (...issues: string[]): Review => ({ verdict: "changes", goalMet: false, issues });
export const passed: Acceptance = { passed: true, results: [{ criterion: "the thing works", met: true, evidence: "ran it" }] };
export const failed: Acceptance = { passed: false, results: [{ criterion: "the thing works", met: false, evidence: "it did not" }] };

// The live-check agent's report when everything holds: the default spec has one criterion, the default baseline one check.
export const livePassed: LiveReport = {
  isLive: { met: true, evidence: "GET /thing returned the new field" },
  criteria: [{ criterion: "the thing works", isUserVisible: true, met: true, evidence: "GET /thing returned 200" }],
  baseline: [{ check: "The service under test (web) answers requests and is healthy", met: true, evidence: "GET /health returned ok" }],
};

export const done = <A>(value: A): AgentTry<A> => ({ outcome: "done", value } as AgentTry<A>);
export const failedAgent = (reason: string, thread?: Thread): AgentTry<never> => ({ outcome: "failed", reason, ...(thread ? { thread } : {}) });

export type AgentRule = readonly [RegExp, (call: number, name: string) => AgentTry<unknown> | typeof BLOCK];
export type AskRule = readonly [RegExp, (call: number, name: string) => Answer | null | typeof BLOCK];
export type WaitRule = readonly [RegExp, (call: number, name: string) => boolean | typeof BLOCK];

export type ScenarioOptions = {
  readonly config?: Cfg;
  readonly version?: number;
  // The id of the run; RUN_ID when missing. A second run of the same repo needs another one.
  readonly runId?: string;
  readonly task?: Partial<Task>;
  // First matching rule wins; agents without a rule do the obvious thing (see `defaultAgent`).
  readonly agents?: ReadonlyArray<AgentRule>;
  // Asks and waits without a rule block the run there (nobody answered yet).
  readonly asks?: ReadonlyArray<AskRule>;
  readonly waits?: ReadonlyArray<WaitRule>;
  readonly crash?: CrashPoint;
  // The product runtime of the fake world (the instance, docker, up outcomes, the model, foreign projects).
  readonly runtime?: Partial<RuntimeWorld>;
  readonly cancelWhenBlocked?: boolean;
  // The state T3 reports for the thread of the agent step with this name; `completed` when missing.
  readonly threadStatuses?: Readonly<Record<string, string>>;
  readonly prompts?: Readonly<Record<string, string>>;
  // The first this many loads of the prompts throw.
  readonly promptLoadFailures?: number;
  readonly setup?: (world: FakeWorld, engine: FakeEngine, threads: FakeRunThreads) => void;
  // A run that blocks stays blocked while this runs (another workflow acts on it); then the run is replayed from the top, as T3 does
  // when the wait it was in ends. The result is the replay's.
  readonly whileWaiting?: (world: FakeWorld, engine: FakeEngine, outcome: RunOutcome) => Promise<void>;
};

export type ScenarioResult = {
  readonly outcome: RunOutcome;
  readonly world: FakeWorld;
  readonly engine: FakeEngine;
  readonly steps: ReadonlyArray<string>;
  // The agent threads of the run, as the end hook saw and left them.
  readonly threads: FakeRunThreads;
};

const dummySchemas = new Proxy({}, { get: () => ({}) }) as StepSchemas;

const handoffOf = (world: FakeWorld, summary: string): Handoff => ({
  worktreePath: "/worktrees/task", branch: "cf/T-0900-the-task", commit: world.nextCommit(), summary,
});

const defaultAgent = (world: FakeWorld, name: string): AgentTry<unknown> => {
  if (name.startsWith("discuss")) return done(spec());
  if (name.startsWith("plan")) return done(plan());
  if (name.startsWith("review")) return done(approve);
  if (name.startsWith("accept")) return done(passed);
  if (name === "live-check") return done(livePassed);
  return done(handoffOf(world, `did ${name}`));
};

// The first rule whose pattern matches the name, and how many times that rule was asked before.
const ruleBook = () => {
  const calls = new Map<RegExp, number>();
  return <R extends readonly [RegExp, (call: number, name: string) => unknown]>(
    rules: ReadonlyArray<R> | undefined, name: string,
  ): { rule: R; call: number } | null => {
    const rule = rules?.find(([re]) => re.test(name));
    if (!rule) return null;
    const call = calls.get(rule[0]) ?? 0;
    calls.set(rule[0], call + 1);
    return { rule, call };
  };
};

export const loadPrompts = (): Record<string, string> => {
  const read = createHost({ log: () => {} }).prompts(PROMPTS_DIR);
  if (!read.ok) throw new Error(read.reason);
  return { ...read.value };
};

export const runScenario = async (opts: ScenarioOptions = {}): Promise<ScenarioResult> => {
  const ruleFor = ruleBook();
  const clock = new FakeClock();
  const world = new FakeWorld(clock, (opts.config ?? baseConfig).baseRef, undefined, opts.runtime);
  const task: Task = { repo: "app", id: "T-0900", title: "The task", brief: "Do the thing.", config: opts.config ?? baseConfig, ...opts.task };
  const engine = new FakeEngine({
    agent: (name) => {
      const hit = ruleFor(opts.agents, name);
      return hit ? hit.rule[1](hit.call, name) as ReturnType<AgentRule[1]> : defaultAgent(world, name);
    },
    ask: (name) => {
      const hit = ruleFor(opts.asks, name);
      return hit ? hit.rule[1](hit.call, name) as ReturnType<AskRule[1]> : BLOCK;
    },
    wait: (name) => {
      const hit = ruleFor(opts.waits, name);
      return hit ? hit.rule[1](hit.call, name) as ReturnType<WaitRule[1]> : BLOCK;
    },
  }, world.github, clock);
  world.github.attach(engine.engine, engine.pullRequests);
  if (opts.crash) engine.crash = opts.crash;
  engine.cancelWhenBlocked = opts.cancelWhenBlocked ?? false;
  const threads = new FakeRunThreads(() => engine.journal, (name) => opts.threadStatuses?.[name] ?? "completed");
  opts.setup?.(world, engine, threads);

  const prompts = opts.prompts ?? loadPrompts();
  let promptLoadsLeft = opts.promptLoadFailures ?? 0;
  const pipeline = createPipeline({
    version: opts.version ?? 8, engine: engine.engine, schemas: dummySchemas, policy, budget, clock,
    pause: async (seconds) => { world.pauses.push(seconds); },
    prompts: { load: async () => {
      if (promptLoadsLeft-- > 0) throw new Error("prompts: disk read failed");
      return prompts;
    } }, git: world.git, github: world.github, runtime: world.runtime, spend: world.spend, walkthrough: world.walkthrough, threads,
  });
  const runId = opts.runId ?? RUN_ID;
  try {
    const runIt = () => engine.runWorkflow(
      runId,
      () => pipeline.body(task, { id: runId }),
      (end) => pipeline.onEnd(task, { id: runId, outcome: end }),
    );
    let outcome = await runIt();
    if (opts.whileWaiting !== undefined && outcome.status === "waiting") {
      await opts.whileWaiting(world, engine, outcome);
      outcome = await runIt();
    }
    return { outcome, world, engine, steps: engine.stepNames(), threads };
  } finally {
    world.dispose();
  }
};

export const answer = (choice: string, reason?: string): Answer => ({ choice, ...(reason === undefined ? {} : { reason }) });
