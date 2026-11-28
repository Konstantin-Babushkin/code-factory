// Scenarios of the cf@7 runtime check (L61 task 3) on the fake engine and the fake product runtime. Each one scripts the
// outside world and asserts only what is observable: what the fake daemon saw, the run outcome, what an agent was told,
// the PR body, the journal. The real Docker lifecycle is not proven here (the operator's live test on `spike` is).
import assert from "node:assert/strict";
import { test } from "node:test";

import { runtimeProjectName } from "../workflows/lib/policy.ts";
import type { Cfg } from "../workflows/lib/pipeline.ts";
import { BLOCK, type FakeEngine } from "./fakes/engine.ts";
import { answer, baseConfig, done, failed, failedAgent, passed, runScenario, RUN_ID, yoloConfig, type ScenarioOptions, type ScenarioResult } from "./fakes/scenario.ts";
import { PLANTED_SECRET, SCENARIO_INSTANCE, webModel, type FakeWorld } from "./fakes/world.ts";

const block = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };
const runtimeConfig: Cfg = { ...yoloConfig, runtime: block };
const PROJECT = runtimeProjectName(SCENARIO_INSTANCE, "pre", RUN_ID)!;
const LOCK = "cf/runtime-lock/app";
const FIXED_PORT = { publishedPorts: [{ hostPort: "8080", containerPort: 8080, protocol: "tcp" }] };

// What the daemon saw of the acceptance stack (project `pre`); the post-merge check of a merged run has its own file.
const preEvents = (r: ScenarioResult): string[] => r.world.runtime.events.filter((e) => !e.includes("-post-"));
const run = (over: ScenarioOptions = {}): Promise<ScenarioResult> => runScenario({ version: 7, config: runtimeConfig, ...over });
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const briefOf = (r: ScenarioResult, agent: string): string => r.engine.agentCalls.find((c) => c.name === agent)?.brief ?? "";
const agentNames = (r: ScenarioResult): string[] => r.engine.agentCalls.map((c) => c.name);
const everythingCfWrote = (r: ScenarioResult): string => JSON.stringify([
  r.engine.journal.filter((j) => j.kind === "step"), r.engine.agentCalls.map((c) => c.brief), r.world.prs.map((p) => p.body), r.engine.logs,
]);

test("happy path: the stack starts at the verified commit, the agent is told where it runs, the stack is stopped, nothing is left", async () => {
  const r = await run();
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.deepEqual(r.world.runtime.projects(), []);
  const n = names(r);
  for (const [before, after] of [["rt-orphans", "discuss"], ["rt-plan-1-1", "rt-start-1-1"], ["rt-start-1-1", "accept-1-1"], ["accept-1-1", "rt-stop-1-1"]]) {
    assert.ok(n.indexOf(before) >= 0 && n.indexOf(before) < n.indexOf(after), `${before} before ${after}: ${n.join(" ")}`);
  }
  const brief = briefOf(r, "accept-1-1");
  assert.match(brief, /commit `head0`/);
  assert.ok(brief.includes(`Compose project: \`${PROJECT}\``), brief);
  assert.ok(brief.includes("- web: web:8080"), brief);
  assert.match(brief, /listening on 8080/);
  assert.match(brief, /docker compose -p cf-spike-pre-\w+ logs/);
  for (const rule of ["Never open an env file", "/run/secrets", "docker inspect", "docker compose config", "prune", "outside the project"]) assert.ok(brief.includes(rule), rule);
  assert.ok(r.world.prs[0].body.includes(`Runtime check: commit head0, project ${PROJECT}, services web: acceptance passed against the running product.`), r.world.prs[0].body);
});

test("every branch of the check logs one line with the run id and the project name", async () => {
  const r = await run();
  const at = `T-0900 runtime (run ${RUN_ID}, project ${PROJECT}): `;
  assert.deepEqual(r.engine.logs.filter((l) => l.includes(" runtime (")), [
    `${at}plan ready`, `${at}start started`, `${at}stopped`, `T-0900 runtime (run ${RUN_ID}): end: project ${PROJECT} stopped`,
    `T-0900 runtime (run ${RUN_ID}): end: project ${runtimeProjectName(SCENARIO_INSTANCE, "post", RUN_ID)} stopped`,
  ]);
});

test("a start that failed and a plan that found conflicts say what they found in their log line", async () => {
  const r = await run({ runtime: { up: "fails", model: (p) => webModel(p, FIXED_PORT) }, config: { ...runtimeConfig, maxReviewRounds: 1 } });
  const lines = r.engine.logs.filter((l) => l.includes(" runtime ("));
  assert.ok(lines.includes(`T-0900 runtime (run ${RUN_ID}, project ${PROJECT}): plan ready; isolation conflicts: web: ports: 8080:8080/tcp`), lines.join("\n"));
  assert.ok(lines.includes(`T-0900 runtime (run ${RUN_ID}, project ${PROJECT}): start failed: docker compose up exited 1`), lines.join("\n"));
  assert.ok(lines.some((l) => l.endsWith("lock taken")), lines.join("\n"));
  assert.ok(!lines.some((l) => l.includes("lock released")), "nothing to give back in the end hook: the stop step did it");
});

test("a failed agent attempt continues its thread on the retry, with the brief of the new stack", async () => {
  const thread = { name: "accept-thread" } as never;
  const r = await run({
    agents: [[/^accept-1-1(#2)?$/, (call) => (call === 0 ? failedAgent("boom", thread) : done(passed))]],
    asks: [[/failed$/, () => answer("retry")]],
  });
  assert.equal(r.outcome.status, "completed");
  const [first, second] = r.engine.agentCalls.filter((c) => c.name.startsWith("accept"));
  assert.equal(first!.options.thread, undefined);
  assert.ok(first!.options.workspace);
  assert.equal(second!.name, "accept-1-1#2");
  assert.equal(second!.options.thread, thread);
  assert.equal(second!.options.workspace, undefined);
  assert.equal(second!.options.timeout, "1 hour");
  assert.ok(second!.brief.includes(`Compose project: \`${PROJECT}\``));
});

test("a worktree path Compose cannot take is refused at the plan and the run stops", async () => {
  const r = await run({ agents: [[/^implement$/, () => done({ worktreePath: "relative/worktree", branch: "b", commit: "c", summary: "s" })]] });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^runtime check refused: project directory "relative\/worktree" is not an absolute path/);
  assert.deepEqual(preEvents(r), []);
});

test("bind mounts the host daemon cannot see are refused at the start; the lock the plan needed is given back", async () => {
  const r = await run({ runtime: { model: (p) => webModel(p, { bindSources: ["/srv/data"] }) } });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^runtime check refused: project directory \/worktrees\/task is not under a host-visible root/);
  assert.deepEqual(preEvents(r), []);
  assert.equal(r.engine.store.get(LOCK), "");
  assert.deepEqual(agentNames(r).filter((a) => a.startsWith("accept")), []);
});

test("a planted secret in the service logs reaches no step result, brief, log line or PR body", async () => {
  const r = await run();
  assert.ok(briefOf(r, "accept-1-1").includes("starting with token [redacted]"));
  assert.ok(!everythingCfWrote(r).includes(PLANTED_SECRET));
});

test("a secret in the acceptance agent's own report is redacted from what cf writes: the fix feedback, the step result, the PR body", async () => {
  const leaking = { passed: false, results: [{ criterion: `token ${PLANTED_SECRET} works`, met: false, evidence: `got ${PLANTED_SECRET} back` }] };
  const r = await run({ agents: [[/^accept-1-1$/, () => done(leaking)], [/^accept-1-2$/, () => done(passed)]] });
  assert.equal(r.outcome.status, "completed");
  const feedback = briefOf(r, "fix-accept-1-1");
  assert.match(feedback, /got \[redacted\] back/);
  assert.ok(!everythingCfWrote(r).includes(PLANTED_SECRET));
});

test("the product does not start: the round is sent back with the redacted log tail, and the next round starts it again", async () => {
  const ups = ["fails", "ok"] as const;
  let call = 0;
  const r = await run({ runtime: { up: () => ups[call++] ?? "ok" } });
  assert.equal(r.outcome.status, "completed");
  const feedback = briefOf(r, "fix-accept-1-1");
  assert.match(feedback, /The product starts at commit head0 and is healthy/);
  assert.match(feedback, /The start failed\.\ndocker compose up exited 1/);
  assert.match(feedback, /starting with token \[redacted\]/);
  assert.deepEqual(agentNames(r).filter((a) => a.startsWith("accept")), ["accept-1-2"]);
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`, `start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("a start that times out is sent back as a failed round, and a product that never starts ends in the round bound, never a pass", async () => {
  const r = await run({ runtime: { up: "times-out" } });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "acceptance still failing after 3 rounds");
  assert.match(briefOf(r, "fix-accept-1-1"), /The start timed out\.\nthe start did not finish within 15 minutes/);
  assert.equal(agentNames(r).filter((a) => a.startsWith("accept")).length, 0);
  assert.equal(r.world.prs.length, 0);
  assert.equal(preEvents(r).filter((e) => e.startsWith("stop:")).length, 3);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("a setup Compose cannot read at this commit is a failed round and starts nothing", async () => {
  const r = await run({ runtime: { model: () => null }, config: { ...runtimeConfig, maxReviewRounds: 1 } });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(preEvents(r), []);
  assert.match(briefOf(r, "fix-accept-1-1") + r.outcome.reason, /docker compose config exited 1|acceptance still failing/);
});

test("Docker missing: the run stops with the reason, no acceptance agent ran, no PR", async () => {
  for (const [runtime, reason] of [[{ docker: "missing" as const }, /the docker binary is missing/], [{ docker: "no-daemon" as const }, /a docker daemon that answers is missing/], [{ instance: null }, /CF_INSTANCE is missing/]] as const) {
    const r = await run({ runtime });
    assert.equal(r.outcome.status, "stopped", String(r.outcome.reason));
    assert.match(r.outcome.reason ?? "", /^runtime check unavailable: /);
    assert.match(r.outcome.reason ?? "", reason);
    assert.deepEqual(agentNames(r).filter((a) => a.startsWith("accept")), []);
    assert.equal(r.world.prs.length, 0);
    assert.deepEqual(preEvents(r), []);
  }
});

test("a join of the stack's network that fails stops the run, and the stack is stopped", async () => {
  const noNetwork = (project: string) => ({ ...webModel(project), services: [{ ...webModel(project).services[0]!, networks: [] }] });
  const r = await run({ runtime: { model: noNetwork } });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /^runtime check joinFailed: cf could not join the network of /);
  assert.deepEqual(agentNames(r).filter((a) => a.startsWith("accept")), []);
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
});

test("the worktree is not at the verified commit: refused, no stack started, the run stops", async () => {
  const r = await run({ setup: (w) => { w.headOverride = "deadbeef"; } });
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "runtime check refused: the worktree HEAD is deadbeef, not the commit head0");
  assert.deepEqual(preEvents(r).filter((e) => e.startsWith("start:")), []);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("an enabled block with problems stops the run before any agent and names every problem", async () => {
  const bad = { ...runtimeConfig, acceptance: false, runtime: { enabled: true, composeFiles: [], readiness: "http" } };
  const r = await run({ config: bad });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(r.engine.agentCalls, []);
  assert.deepEqual(r.steps.filter((s) => !s.startsWith("prompts") && !s.startsWith("id")), []);
  for (const part of ["acceptance is off", "composeFiles lists no Compose file", "service names no service", `readiness "http"`]) assert.ok((r.outcome.reason ?? "").includes(part), `${part} in ${r.outcome.reason}`);
  assert.equal(r.world.prs.length, 0);
});

test("a relative env file, whose values could not be redacted, stops the run before any agent", async () => {
  const r = await run({ config: { ...runtimeConfig, runtime: { ...block, envFile: ".env" } } });
  assert.equal(r.outcome.status, "stopped");
  assert.match(r.outcome.reason ?? "", /envFile "\.env" must be an absolute path/);
  assert.deepEqual(r.engine.agentCalls, []);
  assert.deepEqual(preEvents(r), []);
});

test("a service the Compose model does not have, or one without the healthcheck the block asks for, stops the run before the stack starts", async () => {
  const missing = await run({ runtime: { model: (p) => ({ ...webModel(p), services: [{ ...webModel(p).services[0]!, name: "api" }] }) } });
  assert.equal(missing.outcome.status, "stopped");
  assert.match(missing.outcome.reason ?? "", /^runtime check invalid: service "web" is not in the Compose model \(services: api\)/);
  const bare = await run({ runtime: { model: (p) => webModel(p, { hasHealthcheck: false }) } });
  assert.match(bare.outcome.reason ?? "", /service "web" defines no healthcheck/);
  const accepted = await run({ config: { ...runtimeConfig, runtime: { ...block, readiness: "running" } }, runtime: { model: (p) => webModel(p, { hasHealthcheck: false }) } });
  assert.equal(accepted.outcome.status, "completed");
  for (const r of [missing, bare]) {
    assert.deepEqual(preEvents(r), []);
    assert.deepEqual(agentNames(r).filter((a) => a.startsWith("accept")), []);
  }
});

test("the acceptance agent fails: the stack is already stopped when a person is asked, and stopped again for a retry", async () => {
  const waiting = await run({ agents: [[/^accept-1-1$/, () => failedAgent("boom")]] });
  assert.equal(waiting.outcome.status, "waiting");
  assert.equal(waiting.outcome.waitingOn, "accept-1-1/failed");
  assert.deepEqual(preEvents(waiting), [`start:${PROJECT}`, `stop:${PROJECT}`]);

  const stopped = await run({ agents: [[/^accept-1-1$/, () => failedAgent("timed out")]], asks: [[/failed$/, () => answer("stop")]] });
  assert.equal(stopped.outcome.status, "stopped");
  assert.equal(stopped.outcome.reason, "agent accept-1-1 failed: timed out");
  assert.deepEqual(stopped.world.runtime.projects(), []);

  const retried = await run({
    agents: [[/^accept-1-1$/, (call) => (call === 0 ? failedAgent("boom") : done(passed))]],
    asks: [[/failed$/, () => answer("retry")]],
  });
  assert.equal(retried.outcome.status, "completed");
  assert.deepEqual(preEvents(retried), [`start:${PROJECT}`, `stop:${PROJECT}`, `start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.ok(names(retried).includes("rt-start-1-1#2"));
});

test("the run is cancelled while the stack is up: the end hook stops it", async () => {
  const r = await run({ agents: [[/^accept-1-1$/, () => BLOCK]], cancelWhenBlocked: true });
  assert.equal(r.outcome.status, "cancelled");
  assert.ok(!names(r).includes("rt-stop-1-1"), "the run never reached its own stop step");
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("a run that is stopped by a person at the human gate leaves nothing running either", async () => {
  const r = await run({ config: { ...runtimeConfig, yolo: false }, asks: [[/^human-/, () => answer("close", "no")]] });
  assert.equal(r.outcome.status, "stopped");
  assert.deepEqual(r.world.runtime.projects(), []);
  assert.equal(preEvents(r).filter((e) => e.startsWith("start:")).length, 1);
});

test("a failed stop is logged and recorded, leaves the verdict as it was, and the end hook tries again", async () => {
  const r = await run({ runtime: { stopFails: true } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.world.prs.length, 1);
  const stop = r.engine.journal.find((j) => j.name === "rt-stop-1-1")!.value as { outcome: string; detail: string };
  assert.equal(stop.outcome, "failed");
  assert.match(stop.detail, /docker compose down exited 1/);
  assert.ok(r.engine.logs.some((l) => l.includes(PROJECT) && l.includes("stop failed")), r.engine.logs.join("\n"));
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`, `stop:${PROJECT}`]);
  assert.ok(r.engine.logs.some((l) => l.includes("end: project") && l.includes("stop failed")));
});

test("a crash after the start step was journaled and before the agent: one start in total, the same project, one stop", async () => {
  const r = await run({ crash: { at: "rt-start-1-1", when: "after-journal" } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.outcome.restarts, 1);
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("a replay does not say a journaled outcome again: one plan, one start and one stop line per real run of the step", async () => {
  for (const at of ["rt-plan-1-1", "rt-start-1-1", "rt-stop-1-1"]) {
    const r = await run({ crash: { at, when: "after-journal" } });
    assert.equal(r.outcome.status, "completed", at);
    assert.equal(r.outcome.restarts, 1, at);
    const lines = r.engine.logs.filter((l) => l.includes(` runtime (run ${RUN_ID}, project ${PROJECT}): `));
    assert.deepEqual(lines.map((l) => l.split("): ")[1]), ["plan ready", "start started", "stopped"], `${at}: ${lines.join("\n")}`);
  }
});

test("a crash while the start was in flight: the step runs again under the same project name and the stack is stopped once", async () => {
  const r = await run({ crash: { at: "rt-start-1-1", when: "after-effect" } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `start:${PROJECT}`, `stop:${PROJECT}`]);
  assert.deepEqual(r.world.runtime.projects(), []);
});

test("orphans: a dead run's project is stopped; a live run's, another instance's and a stranger's are not touched", async () => {
  const deadRun = "cf-spike-pre-runthreaddead";
  const liveRun = "cf-spike-pre-runlive1";
  const others = ["cf-other-pre-abc12345", "cf-spike-b-pre-abc12345", "postgres"];
  const r = await run({
    runtime: { foreign: [deadRun, liveRun, ...others] },
    setup: (_w, engine) => { engine.otherRuns.push({ id: "run:live1", status: "running", tags: [] }); },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(preEvents(r).filter((e) => e.startsWith("stop:") && e !== `stop:${PROJECT}`), [`stop:${deadRun}`]);
  assert.deepEqual(r.world.runtime.projects(), [liveRun, ...others]);
  assert.deepEqual(r.engine.journal.find((j) => j.name === "rt-orphans")!.value, [deadRun]);
  assert.ok(r.engine.logs.some((l) => l.includes(deadRun) && l.includes("orphan stopped")));
});

test("orphans: a cleanup that cannot run is logged and does not stop the run there; a failed stop is logged", async () => {
  const noDocker = await run({ runtime: { docker: "missing" } });
  assert.ok(names(noDocker).includes("rt-orphans"));
  assert.ok(noDocker.engine.logs.some((l) => l.includes("orphan cleanup skipped")));
  assert.ok(names(noDocker).includes("rt-plan-1-1"), "the run went on to its plan, which stops it");
  const stuck = await run({ runtime: { foreign: ["cf-spike-pre-runthreaddead"], stopFails: true } });
  assert.equal(stuck.outcome.status, "completed");
  assert.ok(stuck.engine.logs.some((l) => l.includes("cf-spike-pre-runthreaddead") && l.includes("orphan stop failed")));
  assert.deepEqual(stuck.engine.journal.find((j) => j.name === "rt-orphans")!.value, []);
});

// A repo whose second run meets a first one that holds the runtime lock; `whenWoken` says what happens while it waits.
const behindAFirstRun = (holder: string, isHolderLive: boolean, whenWoken: (world: FakeWorld, engine: FakeEngine) => void = () => {}): ScenarioOptions => {
  let seen: { world: FakeWorld; engine: FakeEngine } | null = null;
  return {
    runtime: { model: (p) => webModel(p, FIXED_PORT) },
    setup: (world, engine) => {
      seen = { world, engine };
      if (isHolderLive) engine.otherRuns.push({ id: holder, status: "running", tags: [] });
      engine.store.set(LOCK, holder);
    },
    waits: [[/^rt-lock-1-1-1\/wait$/, () => { whenWoken(seen!.world, seen!.engine); return true; }]],
  };
};

test("conflicting setups: a second run waits while the first holds the lock, then takes it, starts, and gives it back", async () => {
  let startsWhileWaiting = -1;
  const r = await run(behindAFirstRun("run:first", true, (world, engine) => {
    startsWhileWaiting = world.runtime.events.length;
    engine.store.set(LOCK, ""); // the first run stopped its stack
  }));
  assert.equal(r.outcome.status, "completed");
  assert.equal(startsWhileWaiting, 0, "nothing started while the lock was held");
  assert.deepEqual(names(r).filter((n) => /^rt-lock-\d/.test(n)), ["rt-lock-1-1-1", "rt-lock-1-1-1/wait", "rt-lock-1-1-2"]);
  assert.equal(r.engine.waitCalls.find((w) => w.name.startsWith("rt-lock"))?.channel, "cf-runtime-lock");
  assert.equal(r.engine.store.get(LOCK), "");
  assert.ok(r.engine.signals.includes("cf-runtime-lock"));
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
});

test("conflicting setups: while the first run still holds the lock the second one only waits, and starts nothing", async () => {
  const r = await run({ ...behindAFirstRun("run:first", true), waits: [] });
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "rt-lock-1-1-1/wait");
  assert.deepEqual(preEvents(r), []);
  assert.equal(r.engine.store.get(LOCK), "run:first");
  assert.ok(r.engine.logs.some((l) => l.includes("lock waits (held by run:first)")));
});

test("conflicting setups: a lock held by a run that is no longer live is dropped, with no wait", async () => {
  const r = await run(behindAFirstRun("run:crashed", false));
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(names(r).filter((n) => /^rt-lock-\d/.test(n)), ["rt-lock-1-1-1"]);
  assert.ok(r.engine.logs.some((l) => l.includes("lock dropped (held by run:crashed)")));
  assert.equal(r.engine.store.get(LOCK), "");
});

test("conflicting setups: a run that is cancelled with the lock gives it back in the end hook", async () => {
  const r = await run({
    ...behindAFirstRun("run:crashed", false),
    agents: [[/^accept-1-1$/, () => BLOCK]],
    cancelWhenBlocked: true,
  });
  assert.equal(r.outcome.status, "cancelled");
  assert.equal(r.engine.store.get(LOCK), "");
  assert.deepEqual(preEvents(r), [`start:${PROJECT}`, `stop:${PROJECT}`]);
});

test("a lock is kept while its stack could not be stopped, and given back by the end hook", async () => {
  const r = await run({ runtime: { model: (p) => webModel(p, FIXED_PORT), stopFails: true } });
  assert.equal(r.outcome.status, "completed");
  assert.equal(r.engine.journal.some((j) => j.name === "rt-stop-1-1" && (j.value as { outcome: string }).outcome === "failed"), true);
  assert.equal(r.engine.store.get(LOCK), "");
  assert.ok(r.engine.logs.some((l) => l.includes("end: runtime lock released")));
});

test("setups without isolation conflicts take no lock, and a run overlaps with another that holds it", async () => {
  const r = await run({ setup: (_w, engine) => { engine.otherRuns.push({ id: "run:other", status: "running", tags: [] }); engine.store.set(LOCK, "run:other"); } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(names(r).filter((n) => /^rt-lock-\d/.test(n)), []);
  assert.equal(r.engine.store.get(LOCK), "run:other");
  const alone = await run();
  assert.equal(alone.engine.store.has(LOCK), false);
  assert.ok(!alone.engine.signals.includes("cf-runtime-lock"));
});

test("with the switch off a cf@7 run has the steps of a cf@6 run and never touches Docker", async () => {
  for (const scenario of [{}, { agents: [[/^accept-1-1$/, () => done(failed)]] as ScenarioOptions["agents"] }]) {
    for (const config of [{ ...yoloConfig }, { ...yoloConfig, runtime: { ...block, enabled: false } }, baseConfig]) {
      const six = await runScenario({ version: 6, config, ...scenario });
      const seven = await runScenario({ version: 7, config, ...scenario });
      assert.deepEqual(seven.steps, six.steps);
      assert.equal(seven.world.runtime.daemonCalls, 0);
      assert.equal(briefOf(seven, "accept-1-1"), briefOf(six, "accept-1-1"));
    }
  }
});

test("a cf@6 run ignores the runtime block, even an invalid one", async () => {
  const withBlock = await runScenario({ version: 6, config: { ...runtimeConfig, runtime: { enabled: true } } });
  const without = await runScenario({ version: 6, config: yoloConfig });
  assert.deepEqual(withBlock.steps, without.steps);
  assert.equal(withBlock.world.runtime.daemonCalls, 0);
});
