// The workflow file of the PR part of the `github` live scene (tests/live/pr-effects-probe.ts): a throwaway T3 server
// loads it, never the live ~/.t3/workflows and never a Node test. One run does one thing to one PR through the real engine
// adapter's `pullRequests` (lib/ports/engine-t3.ts) inside the real Effect runtime: `ready` or `merge` through
// `T3.pullRequests.act`, or `checks` through `T3.pullRequests.wait` with `until: "checks"`. The run's result is what the
// scene judges. `./lib` is a symlink to the tree under test, made by the scene next to this file's copy.
import { fileURLToPath } from "node:url";

const ENGINE_T3 = fileURLToPath(new URL("./lib/ports/engine-t3.ts", import.meta.url));
const { createT3Engine } = (await import(ENGINE_T3)) as typeof import("../../workflows/lib/ports/engine-t3.ts");

const { workflow } = T3;
const { engine, pullRequests, effectOf } = createT3Engine({ T3, Effect, Option, Schema });

const WAIT_TIMEOUT = "45 seconds";

workflow("cf-pr-probe", {
  version: 1,
  payload: Schema.Struct({
    project: Schema.String,
    url: Schema.String,
    action: Schema.Literals(["ready", "merge", "checks"]),
    mergeMethod: Schema.String,
  }),
}, (payload) =>
  effectOf(function* () {
    const pr = { project: payload.project, url: payload.url };
    const { action } = payload;
    if (action === "checks") {
      const standing = yield* pullRequests.waitForChecks("checks", pr, WAIT_TIMEOUT);
      return { action, standing };
    }
    yield* engine.step(action, Schema.Null, function* () {
      yield* pullRequests.act(pr, action, action === "merge" ? { mergeMethod: payload.mergeMethod } : undefined);
      return null;
    });
    return { action, standing: null };
  }));
