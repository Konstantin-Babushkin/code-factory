// The workflow file of the `engine` live scene (tests/live/engine-scene.ts): a throwaway T3 server loads it, never the
// live ~/.t3/workflows and never a Node test. It drives the real engine adapter (lib/ports/engine-t3.ts) through the real
// Effect runtime, so the casts of `effectOf` and `agentTry`, `{ returns }`, `{ channel }, null` and the timeout of a wait
// meet what T3 actually does with them. The run's result is what the scene judges (judgeProbe in tests/live/engine-scene.ts).
// `./lib` is a symlink to the tree under test, made by the scene next to this file's copy.
import { fileURLToPath } from "node:url";

const ENGINE_T3 = fileURLToPath(new URL("./lib/ports/engine-t3.ts", import.meta.url));
const { createT3Engine } = (await import(ENGINE_T3)) as typeof import("../../workflows/lib/ports/engine-t3.ts");

const { workflow } = T3;
const { engine, effectOf } = createT3Engine({ T3, Effect, Option, Schema });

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
    return { sum, store, refused, woken, signalled, own };
  }));
