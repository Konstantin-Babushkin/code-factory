// cf@9 (L75): a run that waits on a person at the spec gate, the plan gate or the failed-step ask gives its running slot back,
// and takes one again when the run goes on. Observed from outside: the slot sets in the store, the second run of the repo,
// the step names. `holdSlotWhenBlocked: true` and cf@8 keep the slot as before.
import assert from "node:assert/strict";
import { test } from "node:test";

import { BLOCK, type FakeEngine } from "./fakes/engine.ts";
import {
  answer, baseConfig, done, failedAgent, RUN_ID, runScenario, spec, type AgentRule, type AskRule, type ScenarioOptions, type ScenarioResult,
} from "./fakes/scenario.ts";
import type { Cfg } from "../workflows/lib/pipeline.ts";

const RUNNING = "cf/slots/app/running";
const REVIEWING = "cf/slots/app/reviewing";
const SECOND_RUN = "run:test0000000000000002";
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const running = (r: ScenarioResult): unknown => r.engine.store.get(RUNNING);
const solo: Cfg = { ...baseConfig, maxRunning: 1 };

// The three asks, each reached by a repo config and an agent script, and the answer that lets the run go on.
type Gate = {
  readonly name: string;
  readonly ask: RegExp;
  readonly askName: string;
  readonly releaseStep: string;
  readonly retakeStep: string;
  readonly config: Cfg;
  readonly agents: ReadonlyArray<AgentRule>;
  readonly goOn: ReadonlyArray<ReadonlyArray<AskRule>>;
  readonly stop: AskRule;
};
const implementBlocks: AgentRule = [/^implement$/, () => BLOCK];
const gates: ReadonlyArray<Gate> = [
  {
    name: "spec gate", ask: /^spec-gate-1$/, askName: "spec-gate-1", releaseStep: "slot-release-spec-1", retakeStep: "slot-spec-1-1",
    config: { ...solo, specGate: "human" }, agents: [[/^spec-revise-1$/, () => done(spec())], implementBlocks],
    goOn: [[[/^spec-gate-1$/, () => answer("approve")]], [[/^spec-gate-1$/, () => answer("revise", "more")]]],
    stop: [/^spec-gate-1$/, () => answer("close", "no")],
  },
  {
    name: "plan gate", ask: /^plan-gate-1$/, askName: "plan-gate-1", releaseStep: "slot-release-plan-1", retakeStep: "slot-plan-1-1",
    config: { ...solo, planGate: "human" }, agents: [implementBlocks],
    goOn: [[[/^plan-gate-1$/, () => answer("approve")]], [[/^plan-gate-1$/, () => answer("revise", "more")]]],
    stop: [/^plan-gate-1$/, () => answer("close", "no")],
  },
  {
    name: "failed-step ask", ask: /^discuss\/failed$/, askName: "discuss/failed", releaseStep: "slot-release-failed-discuss", retakeStep: "slot-failed-discuss-1",
    config: solo,
    agents: [[/^discuss$/, (call) => (call === 0 ? failedAgent("crashed") : done(spec()))], implementBlocks],
    goOn: [[[/^discuss\/failed$/, () => answer("retry")]]],
    stop: [/^discuss\/failed$/, () => answer("stop")],
  },
];

// Blocks at the ask: nobody answered yet.
const blockedAt = (gate: Gate, over: Partial<ScenarioOptions> = {}): Promise<ScenarioResult> =>
  runScenario({ version: 9, config: gate.config, agents: gate.agents, ...over });

for (const gate of gates) {
  test(`cf@9, ${gate.name}: the run waits without its slot, is not counted as reviewing, and a second run of the repo starts`, async () => {
    const first = await blockedAt(gate);
    assert.equal(first.outcome.waitingOn, gate.askName);
    assert.deepEqual(running(first), []);
    assert.equal(first.engine.store.get(REVIEWING), undefined);
    assert.ok(names(first).includes(gate.releaseStep));
    assert.match(first.engine.logs.join("\n"), new RegExp(`slot released while waiting at the .* ask .* \\(run ${RUN_ID}\\)`));

    const second = await runScenario({
      version: 9, config: gate.config, agents: gate.agents, runId: SECOND_RUN, task: { id: "T-0901" },
      setup: (_w, e) => {
        for (const [key, value] of first.engine.store) e.store.set(key, value);
        e.otherRuns.push({ id: RUN_ID, status: "waiting", tags: ["cf", "app"] });
      },
    });
    assert.ok(second.engine.agentCalls.some((c) => c.name === "discuss"), "the second run got its start slot");
  });

  test(`cf@9, ${gate.name}: with holdSlotWhenBlocked the run keeps its slot and a second run waits for one`, async () => {
    const config = { ...gate.config, holdSlotWhenBlocked: true };
    const first = await blockedAt(gate, { config });
    assert.deepEqual(running(first), [RUN_ID]);
    assert.ok(!names(first).some((n) => n.startsWith("slot-release-")));
    const second = await runScenario({
      version: 9, config, agents: gate.agents, runId: SECOND_RUN, task: { id: "T-0901" },
      setup: (_w, e) => {
        for (const [key, value] of first.engine.store) e.store.set(key, value);
        e.otherRuns.push({ id: RUN_ID, status: "waiting", tags: ["cf", "app"] });
      },
    });
    assert.equal(second.outcome.waitingOn, "slot-start-1/wait");
  });

  test(`cf@9, ${gate.name}: with the flag on, or on cf@8 with it off, the steps are those of cf@8 with it off`, async () => {
    for (const goOn of gate.goOn) {
      const old = await blockedAt(gate, { version: 8, asks: goOn });
      const held = await blockedAt(gate, { config: { ...gate.config, holdSlotWhenBlocked: true }, asks: goOn });
      const oldFlagOff = await blockedAt(gate, { version: 8, config: { ...gate.config, holdSlotWhenBlocked: false }, asks: goOn });
      assert.deepEqual(held.steps, old.steps);
      assert.deepEqual(oldFlagOff.steps, old.steps);
      assert.deepEqual(running(old), [RUN_ID]);
    }
  });

  gate.goOn.forEach((goOn, i) => {
    test(`cf@9, ${gate.name}: after the answer the run takes a slot again (${i === 0 ? "approve" : "revise"})`, async () => {
      const r = await blockedAt(gate, { asks: goOn });
      assert.equal(r.outcome.status, "waiting");
      assert.ok(names(r).includes(gate.releaseStep));
      assert.ok(names(r).includes(gate.retakeStep));
      assert.match(r.engine.logs.join("\n"), new RegExp(`slot taken again \\(run ${RUN_ID}\\)`));
      assert.deepEqual(running(r), [RUN_ID]);
    });
  });

  test(`cf@9, ${gate.name}: the review cap does not hold back the slot after the answer, and the run is not marked reviewing`, async () => {
    let engine: FakeEngine | null = null;
    const r = await blockedAt(gate, {
      config: { ...gate.config, wipReviewCap: 1 },
      asks: gate.goOn[0].map(([re, answerWith]): AskRule => [re, (call, name) => {
        engine?.otherRuns.push({ id: "run:rev", status: "waiting", tags: [] });
        engine?.store.set(REVIEWING, ["run:rev"]);
        return answerWith(call, name);
      }]),
      setup: (_w, e) => { engine = e; },
    });
    assert.deepEqual(running(r), [RUN_ID]);
    assert.deepEqual(r.engine.store.get(REVIEWING), ["run:rev"]);
  });

  test(`cf@9, ${gate.name}: when the repo is full after the answer the run waits for a slot, and wakes on the signal`, async () => {
    let engine: FakeEngine | null = null;
    const takeSlot: AskRule = [gate.ask, (call, name) => {
      engine?.otherRuns.push({ id: "run:other", status: "running", tags: [] });
      engine?.store.set(RUNNING, ["run:other"]);
      return gate.goOn[0][0][1](call, name);
    }];
    const r = await blockedAt(gate, { asks: [takeSlot], setup: (_w, e) => { engine = e; } });
    assert.equal(r.outcome.waitingOn, `${gate.retakeStep}/wait`);
    assert.deepEqual(running(r), ["run:other"]);
  });

  test(`cf@9, ${gate.name}: a run stopped at the ask holds no slot, takes none, and its end signals the waiting runs`, async () => {
    const r = await blockedAt(gate, { asks: [gate.stop] });
    assert.equal(r.outcome.status, "stopped");
    assert.deepEqual(running(r), []);
    assert.deepEqual(r.engine.store.get(REVIEWING), []);
    assert.ok(!names(r).some((n) => n.startsWith(gate.retakeStep)));
    assert.ok(r.engine.signals.includes("cf-slot"));
  });
}

test("cf@9: a run cancelled while it waits at an ask ends clean, its slot already given back", async () => {
  const r = await runScenario({ version: 9, config: { ...solo, specGate: "human" }, cancelWhenBlocked: true });
  assert.equal(r.outcome.status, "cancelled");
  assert.deepEqual(running(r), []);
});

test("cf@9: a second round at the spec gate gives the slot back again, with its own step names", async () => {
  const r = await runScenario({
    version: 9, config: { ...solo, specGate: "human" },
    asks: [[/^spec-gate-1$/, () => answer("revise", "more")]],
    agents: [[/^spec-revise-1$/, () => done(spec({ ambiguity: 0.9, questions: ["still?"] }))]],
  });
  assert.equal(r.outcome.waitingOn, "spec-gate-2");
  const slotSteps = names(r).filter((n) => n.startsWith("slot-"));
  assert.deepEqual(slotSteps, ["slot-start-1", "slot-release-spec-1", "slot-spec-1-1", "slot-release-spec-2"]);
  assert.deepEqual(running(r), []);
});

test("cf@9: a usage-limit failure asks nobody and keeps the slot", async () => {
  const r = await runScenario({
    version: 9, config: solo, waits: [[/pause-wait/, () => false]],
    agents: [[/^discuss$/, () => failedAgent("429 rate limit")], [/^discuss#2$/, () => BLOCK]],
  });
  assert.ok(!names(r).some((n) => n.startsWith("slot-release-")));
  assert.deepEqual(running(r), [RUN_ID]);
});

test("cf@9: the review gate keeps its rule, the run gives its slot back there and counts as reviewing", async () => {
  const r = await runScenario({ version: 9, config: solo });
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.deepEqual(running(r), []);
  assert.deepEqual(r.engine.store.get(REVIEWING), [RUN_ID]);
  assert.ok(names(r).includes("slot-release-0"));
});

// L85: strict FIFO. The repo is full (maxRunning 1); three runs ask for the start slot, the slot is freed one at a time.
const QUEUE = "cf/slots/app/queue";
const STARTERS = "cf/slots/app/starters";
const HOLDER = "run:holder";
const THIRD_RUN = "run:test0000000000000003";
const fifo: Cfg = { ...baseConfig, maxRunning: 1, yolo: true };

// One run of the repo looks for its start slot against the shared store; the other runs in `live` are alive, the run itself is not blocked
// after it has the slot (its first agent blocks).
const lookFor = (runId: string, store: ReadonlyMap<string, unknown>, live: ReadonlyArray<string>): Promise<ScenarioResult> =>
  runScenario({
    version: 10, config: fifo, runId, agents: [[/^discuss$/, () => BLOCK]],
    setup: (_w, e) => {
      for (const [key, value] of store) e.store.set(key, value);
      for (const id of live.filter((x) => x !== runId)) e.otherRuns.push({ id, status: "waiting", tags: ["cf", "app"] });
    },
  });

test("cf@10: three waiters get the slot in request order, whichever of them looks first after a release", async () => {
  const ids = [RUN_ID, SECOND_RUN, THIRD_RUN];
  const store = new Map<string, unknown>([[RUNNING, [HOLDER]]]);
  const logs: string[] = [];
  for (const id of ids) {
    const r = await lookFor(id, store, [HOLDER, ...ids]);
    assert.equal(r.outcome.waitingOn, "slot-start-1/wait");
    for (const [key, value] of r.engine.store) store.set(key, value);
    logs.push(...r.engine.logs);
  }
  assert.deepEqual(store.get(QUEUE), ids);
  assert.match(logs.join("\n"), new RegExp(`queued for a slot \\(run ${THIRD_RUN}\\), place 3 of 3`));

  // The slot is freed; the waiters wake in the worst order: last first. Only the head takes it, then the next head the next free slot.
  const waiting = [...ids];
  const took: string[] = [];
  while (waiting.length > 0) {
    store.set(RUNNING, []);
    for (const id of [...waiting].reverse()) {
      const r = await lookFor(id, store, [...waiting]);
      for (const [key, value] of r.engine.store) store.set(key, value);
      if ((store.get(RUNNING) as string[]).includes(id)) {
        took.push(id);
        waiting.splice(waiting.indexOf(id), 1);
        assert.match(r.engine.logs.join("\n"), new RegExp(`slot taken from the queue \\(run ${id}\\), ${waiting.length} still waiting`));
        assert.equal(r.engine.signals.includes("cf-slot"), waiting.length > 0, "the next head is woken when one is waiting");
        break;
      }
    }
  }
  assert.deepEqual(took, ids);
  assert.deepEqual(store.get(QUEUE), []);
});

test("cf@10: a run coming back after a gate joins behind the waiters already queued", async () => {
  const gate = gates[1];
  let engine: FakeEngine | null = null;
  const r = await runScenario({
    version: 10, config: gate.config, agents: gate.agents,
    asks: [[gate.ask, (call, name) => {
      engine?.otherRuns.push({ id: HOLDER, status: "running", tags: [] }, { id: SECOND_RUN, status: "waiting", tags: [] });
      engine?.store.set(RUNNING, [HOLDER]);
      engine?.store.set(QUEUE, [SECOND_RUN]);
      return gate.goOn[0][0][1](call, name);
    }]],
    setup: (_w, e) => { engine = e; },
  });
  assert.equal(r.outcome.waitingOn, `${gate.retakeStep}/wait`);
  assert.deepEqual(r.engine.store.get(QUEUE), [SECOND_RUN, RUN_ID]);
});

test("cf@10: a dead run at the head of the queue is skipped, and the run that ends leaves the queue", async () => {
  const skipped = await lookFor(SECOND_RUN, new Map([[RUNNING, []], [QUEUE, ["run:dead", SECOND_RUN, THIRD_RUN]]]), [SECOND_RUN, THIRD_RUN]);
  assert.deepEqual(skipped.engine.store.get(RUNNING), [SECOND_RUN]);
  assert.deepEqual(skipped.engine.store.get(QUEUE), [THIRD_RUN]);

  const stopped = await runScenario({
    version: 10, config: fifo, cancelWhenBlocked: true,
    setup: (_w, e) => {
      e.otherRuns.push({ id: HOLDER, status: "running", tags: [] });
      e.store.set(RUNNING, [HOLDER]);
    },
  });
  assert.equal(stopped.outcome.status, "cancelled");
  assert.deepEqual(stopped.engine.store.get(QUEUE), []);
});

test("cf@10: a run the review cap refuses keeps its place in line", async () => {
  const r = await runScenario({
    version: 10, config: { ...fifo, wipReviewCap: 1 }, agents: [[/^discuss$/, () => BLOCK]],
    setup: (_w, e) => {
      e.otherRuns.push({ id: "run:rev", status: "waiting", tags: [] }, { id: SECOND_RUN, status: "waiting", tags: [] });
      e.store.set(REVIEWING, ["run:rev"]);
      e.store.set(QUEUE, [RUN_ID, SECOND_RUN]);
    },
  });
  assert.equal(r.outcome.waitingOn, "slot-start-1/wait");
  assert.deepEqual(r.engine.store.get(QUEUE), [RUN_ID, SECOND_RUN]);
  assert.deepEqual(r.engine.store.get(RUNNING) ?? [], []);
  assert.deepEqual(r.engine.store.get(STARTERS), [RUN_ID]);
});

test("cf@10: a run without the cap check passes a capped start waiter at the head, which keeps its place", async () => {
  const gate = gates[1];
  let engine: FakeEngine | null = null;
  const r = await runScenario({
    version: 10, config: { ...gate.config, wipReviewCap: 1 }, agents: gate.agents,
    asks: [[gate.ask, (call, name) => {
      engine?.otherRuns.push({ id: "run:rev", status: "waiting", tags: [] }, { id: SECOND_RUN, status: "waiting", tags: [] });
      engine?.store.set(REVIEWING, ["run:rev"]);
      engine?.store.set(QUEUE, [SECOND_RUN]);
      engine?.store.set(STARTERS, [SECOND_RUN]);
      return gate.goOn[0][0][1](call, name);
    }]],
    setup: (_w, e) => { engine = e; },
  });
  assert.deepEqual(r.engine.store.get(RUNNING), [RUN_ID], "the gate re-acquire got the slot");
  assert.deepEqual(r.engine.store.get(QUEUE), [SECOND_RUN], "the capped run is still queued");
  assert.match(r.engine.logs.join("\n"), /slot taken again/);
});

test("cf@10: a write by a run that steps at the same moment is not lost, and the repo never goes over maxRunning", async () => {
  const r = await runScenario({
    version: 10, config: fifo, agents: [[/^discuss$/, () => BLOCK]],
    setup: (_w, e) => {
      e.otherRuns.push({ id: SECOND_RUN, status: "waiting", tags: [] });
      const entry = e.engine.store.entry;
      // The other run's step lands just before this run's write of each key: it queues itself, then takes the free slot.
      const racers: Readonly<Record<string, ReadonlyArray<string>>> = { [QUEUE]: [SECOND_RUN], [RUNNING]: [SECOND_RUN] };
      const raced = new Set<string>();
      (e.engine.store as { entry: typeof entry }).entry = ((key: string, schema: never) => {
        const real = entry(key, schema);
        const other = racers[key];
        if (other === undefined) return real;
        return { ...real, update: (f: never) => {
          if (!raced.has(key)) { raced.add(key); e.store.set(key, other); }
          return real.update(f);
        } };
      }) as typeof entry;
    },
  });
  assert.equal(r.outcome.waitingOn, "slot-start-1/wait", "the other run took the slot first: this run waits");
  assert.deepEqual(r.engine.store.get(RUNNING), [SECOND_RUN]);
  assert.deepEqual(r.engine.store.get(QUEUE), [SECOND_RUN, RUN_ID], "the other run's queue entry survived this run's join");
});

test("cf@10: a human-review fix round that is itself reviewing passes a start waiter the review cap holds (no deadlock)", async () => {
  let engine: FakeEngine | null = null;
  const r = await runScenario({
    version: 10, config: { ...baseConfig, wipReviewCap: 1 },
    asks: [[/^human-/, (call) => {
      if (call === 0) {
        // The start waiter queued while this run waited in review: it is counted in `reviewing`, so the cap holds the waiter, not the fix round.
        engine?.otherRuns.push({ id: SECOND_RUN, status: "waiting", tags: [] });
        engine?.store.set(QUEUE, [SECOND_RUN]);
        engine?.store.set(STARTERS, [SECOND_RUN]);
        return answer("changes", "again");
      }
      return answer("merge");
    }]],
    setup: (_w, e) => { engine = e; },
  });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(r.steps.filter((s) => s.startsWith("slot-h1")), ["slot-h1-1:step"], "the fix round got the slot at once");
  assert.deepEqual(r.engine.store.get(QUEUE), [SECOND_RUN], "the start waiter keeps its place");
});
