// The real engine adapter (cf-ports task 3, L59): maps ports/engine.ts onto the T3 workflow globals. The globals
// are arguments, not read here, so cf.ts stays the one file that touches them; T3's shapes (Option, Schema,
// Effect) stop in this file. tests/engine-t3.test.ts checks every mapping against a typed fake of the globals
// (tests/fakes/t3-globals.ts) and Stryker mutates the file; what the real runtime does with these effects is checked by
// the `engine` scene of `make contract.live` (tests/live/engine-scene.ts), which runs this adapter in a probe workflow on
// a throwaway T3 server: the real Effect.gen driving `effectOf`, and T3 accepting `{ returns }`, `{ channel }, null` and
// a wait with a timeout. `T3.pullRequests` is run there too, by the `github` scene (tests/live/pr-effects-probe.ts, probe
// workflow tests/live/pr-probe.ts): `act` ready and merge on a PR of code-factory-smoke, and `wait` until checks on it once
// merged. The `engine` scene also restarts the throwaway server under a probe run's `wait` and judges that the replay ran no
// journaled step again (tests/live/engine-probe.ts, cf-engine-restart-probe).
import type {
  AgentOptions, AgentTry, AskOptions, Answer, Eff, Engine, Flow, PullRequestEffects, PullRequestRef, PullRequestStanding,
  RunInfo, Sch, StepRetry, StepTry, StoreEntry,
} from "./engine.ts";

export type T3Globals = {
  readonly T3: typeof T3;
  readonly Effect: typeof Effect;
  readonly Option: typeof Option;
  readonly Schema: typeof Schema;
  // Only a `stepTry` with `retry` needs it; cf.ts passes it.
  readonly Schedule?: typeof Schedule;
};
export type T3Engine = {
  readonly engine: Engine;
  // T3.pullRequests, handed to the GitHub port (ports/github.ts) and to nothing else.
  readonly pullRequests: PullRequestEffects;
  // A flow as the Effect T3 runs: the body and end hook of a workflow.
  effectOf<A>(flow: () => Flow<A>): Effect.Effect<A>;
};

export const createT3Engine = ({ T3, Effect, Option, Schema, Schedule }: T3Globals): T3Engine => {
  const wrap = <A>(x: Effect.Effect<A>): Eff<A> => x as unknown as Eff<A>;
  const effectOf = <A>(flow: () => Flow<A>): Effect.Effect<A> =>
    Effect.gen(flow as unknown as () => Generator<Effect.Effect<unknown>, A, unknown>);

  const entry = <A>(key: string, schema: Sch<A>): StoreEntry<A> => {
    const s = T3.store.entry(key, schema);
    return {
      get: wrap(Effect.map(s.get, (o) => Option.getOrNull(o))),
      set: (value) => wrap(s.set(value)),
      update: (f) => wrap(Effect.map(s.update((cur) => f(Option.getOrNull(cur))), (o) => Option.getOrNull(o))),
    };
  };

  const engine: Engine = {
    step: (name, returns, body) => wrap(T3.step(name, { returns }, effectOf(body))),
    stepTry: <A>(name: string, returns: Sch<A>, body: () => Flow<A>, options?: { readonly retry?: StepRetry }) => {
      const retry = options?.retry;
      if (retry === undefined) return wrap(T3.step.try(name, { returns }, effectOf(body))) as Eff<StepTry<A>>;
      if (Schedule === undefined) throw new Error(`step ${name} asks for a retry, but the Schedule global was not given to the engine`);
      const schedule = Schedule.exponential(`${retry.seconds} seconds`);
      return wrap(T3.step.try(name, { returns, retry: { times: retry.times, schedule } }, effectOf(body))) as Eff<StepTry<A>>;
    },
    attempt: <A>(body: () => Flow<A>) =>
      wrap(Effect.match(effectOf(body), {
        onFailure: (error): StepTry<A> => ({ outcome: "failed", reason: error instanceof Error ? error.message : String(error) }),
        onSuccess: (value): StepTry<A> => ({ outcome: "done", value }),
      })) as Eff<StepTry<A>>,
    agentTry: <A>(name: string, options: AgentOptions<A>) =>
      wrap(T3.agent.try(name, options as unknown as T3Types.AgentOptions & { readonly returns: Sch<A> })) as unknown as Eff<AgentTry<A>>,
    ask: (name: string, options: AskOptions) =>
      wrap(Effect.map(T3.ask(name, options), (o) => Option.getOrNull(o))) as Eff<Answer | null>,
    wait: (name, { channel, timeout }) =>
      wrap(Effect.map(T3.wait(name, { channel, timeout, returns: Schema.Null }), (o) => Option.isSome(o))),
    sleep: (name, duration) => wrap(T3.sleep(name, duration)),
    title: (text) => wrap(T3.title(text)),
    tags: (values) => wrap(T3.tags(values)),
    stop: (reason) => wrap(T3.stop(reason)),
    skip: (reason) => wrap(T3.skip(reason)),
    logInfo: (message) => wrap(Effect.logInfo(message)),
    promise: (run) => wrap(Effect.promise(run)),
    store: { entry },
    signalAll: (channel) => wrap(T3.signalAll({ channel }, null)),
    runs: (workflow) =>
      wrap(Effect.map(T3.runs({ workflow }), (rs): ReadonlyArray<RunInfo> => rs.map((r) => ({ id: r.id, status: r.status, tags: r.tags })))),
  };
  const pullRequests: PullRequestEffects = {
    act: (pr: PullRequestRef, action, options) => wrap(T3.pullRequests.act(pr, action, options)),
    waitForChecks: (name, pr, timeout) =>
      wrap(Effect.map(T3.pullRequests.wait(name, pr, { until: "checks", timeout }),
        (o): PullRequestStanding | null => (Option.isNone(o) ? null : { state: o.value.state, checks: o.value.checks }))),
  };
  return { engine, pullRequests, effectOf };
};
