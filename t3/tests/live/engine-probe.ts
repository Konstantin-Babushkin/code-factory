// The workflow file of the `engine` live scene (tests/live/engine-scene.ts): a throwaway T3 server loads it, never the
// live ~/.t3/workflows and never a Node test. It drives the real engine adapter (lib/ports/engine-t3.ts) through the real
// Effect runtime, so the casts of `effectOf` and `agentTry`, `{ returns }`, `{ channel }, null` and the timeout of a wait
// meet what T3 actually does with them. The run's result is what the scene judges (judgeProbe in tests/live/engine-scene.ts).
// It holds two workflows: the one run start to end, and the restart probe the scene stops the server under (below).
// `./lib` is a symlink to the tree under test, made by the scene next to this file's copy.
import { fileURLToPath } from "node:url";

const ENGINE_T3 = fileURLToPath(new URL("./lib/ports/engine-t3.ts", import.meta.url));
const { createT3Engine } = (await import(ENGINE_T3)) as typeof import("../../workflows/lib/ports/engine-t3.ts");

const PIPELINE = fileURLToPath(new URL("./lib/pipeline.ts", import.meta.url));
const { createStepBodies } = (await import(PIPELINE)) as typeof import("../../workflows/lib/pipeline.ts");

const { workflow } = T3;
const { engine, effectOf } = createT3Engine({ T3, Effect, Option, Schema });
const { ioSaying } = createStepBodies(engine);

const WORKFLOW = "cf-engine-probe";
const Maybe = Schema.NullOr(Schema.Number);

workflow(WORKFLOW, { version: 1, payload: Schema.Struct({ channel: Schema.String }) }, (payload, run) =>
  effectOf(function* () {
    yield* engine.title("engine probe");
    yield* engine.tags(["engine-probe"]);
    const sum = yield* engine.step("sum", Schema.Number, function* () {
      yield* engine.logInfo("engine probe: sum");
      return 40 + 2;
    });
    const counter = engine.store.entry("engine-probe/counter", Schema.Number);
    const store = yield* engine.step("store", Schema.Struct({ first: Maybe, afterSet: Maybe, updated: Maybe, afterUpdate: Maybe }), function* () {
      const first = yield* counter.get;
      yield* counter.set(1);
      const afterSet = yield* counter.get;
      const updated = yield* counter.update((current) => (current ?? 0) + 1);
      const afterUpdate = yield* counter.get;
      return { first, afterSet, updated, afterUpdate };
    });
    const refused = yield* engine.stepTry("refuses", Schema.String, function* () {
      yield* engine.logInfo("engine probe: about to refuse");
      throw new Error("refused on purpose");
    });
    const woken = yield* engine.wait("nobody-signals", { channel: payload.channel, timeout: "1 second" });
    const signalled = yield* engine.step("signal", Schema.Number, function* () {
      return yield* engine.signalAll(payload.channel);
    });
    const own = yield* engine.step("runs", Schema.Struct({ listed: Schema.Boolean, tags: Schema.Array(Schema.String) }), function* () {
      const listed = yield* engine.runs(WORKFLOW);
      const self = listed.find((r) => r.id === run.id);
      return { listed: self !== undefined, tags: self?.tags ?? [] };
    });
    // The step bodies of the pipeline itself (`ioSaying`, T-0238): a promise through the engine, then a say that is a
    // generator, or a plain effect. They failed with "is not iterable" on the real runtime while the fake passed.
    const sayWith = function* (line: string) {
      yield* engine.logInfo(line);
    };
    const saying = yield* engine.step("saying", Schema.Number, ioSaying(async () => 7, (value) => sayWith(`engine probe: said after ${value}`)));
    const sayingEffect = yield* engine.step("saying-effect", Schema.Number, ioSaying(async () => 8, (value) => engine.logInfo(`engine probe: said as an effect after ${value}`)));
    return { sum, store, refused, woken, signalled, own, saying, sayingEffect };
  }));

// The restart probe: what the scene's server restart must not change. Each journaled unit (a step, a stepTry, a step that
// writes to the store) counts its own executions in a store entry, the wait outlives the restart, and the last step reads
// the counts and the written value back: a unit the replay ran again counts 2, a write the restart lost reads null.
// A store write outside a step is not journaled: measured on T3 0.1.12, it ran again on the replay (count 2). That is why the
// pipeline keeps every store access inside a step, and why none is made outside one here.
const RESTART_WORKFLOW = "cf-engine-restart-probe";
const Executions = Schema.Struct({ first: Maybe, tried: Maybe, written: Maybe, value: Maybe });

workflow(RESTART_WORKFLOW, { version: 1, payload: Schema.Struct({ channel: Schema.String }) }, (payload, run) =>
  effectOf(function* () {
    const entryOf = (name: string) => engine.store.entry(`engine-restart-probe/${run.id}/${name}`, Schema.Number);
    const bump = (name: string) => entryOf(name).update((current) => (current ?? 0) + 1);
    const first = yield* engine.step("first", Schema.Number, function* () {
      return (yield* bump("first")) ?? 0;
    });
    const tried = yield* engine.stepTry("tried", Schema.Number, function* () {
      return (yield* bump("tried")) ?? 0;
    });
    const written = yield* engine.step("written", Schema.Number, function* () {
      yield* bump("written");
      yield* entryOf("value").set(10);
      return (yield* entryOf("value").update((current) => (current ?? 0) + 1)) ?? 0;
    });
    const woken = yield* engine.wait("hold", { channel: payload.channel, timeout: "10 minutes" });
    const executed = yield* engine.step("after", Executions, function* () {
      return { first: yield* entryOf("first").get, tried: yield* entryOf("tried").get, written: yield* entryOf("written").get, value: yield* entryOf("value").get };
    });
    return { first, tried, written, woken, executed };
  }));
