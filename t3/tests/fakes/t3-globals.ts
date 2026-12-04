// A typed fake of the globals T3 injects into a workflow file (T3, Effect, Option, Schema; shapes in
// types/t3.d.ts), for the test of the engine adapter (ports/engine-t3.ts). An Effect is a description that runs when
// a test runs it: the fake records every T3 call with its arguments in `calls`, answers from `script`, and keeps
// store entries in memory. What it cannot show is how the real runtime journals, replays or schedules.
import type { T3Globals } from "../../workflows/lib/ports/engine-t3.ts";

export type FakeCall = { readonly op: string; readonly args: ReadonlyArray<unknown> };

export class StoppedRun extends Error {}
export class SkippedRun extends Error {}

export const some = <A>(value: A): Option.Option<A> => ({ _tag: "Some", value });
export const none: Option.Option<never> = { _tag: "None" };

export const NULL_SCHEMA: Schema.Schema<null> = { Type: null };

class FakeEffect<A> implements Effect.Effect<A> {
  readonly run: () => Promise<A>;
  constructor(run: () => Promise<A>) {
    this.run = run;
  }
  *[Symbol.iterator](): Generator<Effect.Effect<unknown>, A, unknown> {
    return (yield this as Effect.Effect<unknown>) as A;
  }
  pipe<B>(f: (self: Effect.Effect<A>) => B): B {
    return f(this);
  }
}
const effect = <A>(run: () => Promise<A>): Effect.Effect<A> => new FakeEffect(run);
export const runEffect = <A>(e: Effect.Effect<A>): Promise<A> => (e as FakeEffect<A>).run();

const unused = (name: string) => (): never => {
  throw new Error(`the fake T3 has no ${name}: the adapter does not use it`);
};

export type FakeScript = {
  answer: Option.Option<T3Types.Answer>;
  waited: Option.Option<unknown>;
  agent: T3Types.AgentTry<unknown>;
  signalled: number;
  runs: ReadonlyArray<T3Types.Run>;
  standing: Option.Option<T3Types.PullRequestStanding>;
};

export type FakeT3 = {
  readonly globals: T3Globals;
  readonly calls: FakeCall[];
  readonly script: FakeScript;
};

export const createFakeT3 = (): FakeT3 => {
  const calls: FakeCall[] = [];
  const record = (op: string, ...args: unknown[]): void => {
    calls.push({ op, args });
  };
  const script: FakeScript = {
    answer: none, waited: none, agent: { outcome: "failed", reason: "not scripted" }, signalled: 0, runs: [], standing: none,
  };

  const done = <A>(op: string, value: A, ...args: unknown[]): Effect.Effect<A> => {
    record(op, ...args);
    return effect(async () => value);
  };

  // A failed effect ends the generated effect and is not thrown into the generator (a try/catch around `yield*` does
  // not catch it on T3 0.1.12, docs/design/cf-ports.md); only Effect.match (and T3.step.try) catch it.
  const gen = <A>(body: () => Generator<Effect.Effect<unknown>, A, unknown>): Effect.Effect<A> =>
    effect(async () => {
      const steps = body();
      let next = steps.next();
      while (next.done !== true) next = steps.next(await runEffect(next.value));
      return next.value;
    });

  const map = ((first: unknown, second?: unknown) => {
    const apply = <A, B>(self: Effect.Effect<A>, f: (a: A) => B): Effect.Effect<B> => effect(async () => f(await runEffect(self)));
    return typeof first === "function"
      ? (self: Effect.Effect<unknown>) => apply(self, first as (a: unknown) => unknown)
      : apply(first as Effect.Effect<unknown>, second as (a: unknown) => unknown);
  }) as typeof Effect.map;

  const effectGlobal: typeof Effect = {
    succeed: (value) => effect(async () => value),
    sync: (thunk) => effect(async () => thunk()),
    promise: (thunk) => {
      record("Effect.promise");
      return effect(thunk);
    },
    die: (defect) => effect(async () => { throw defect; }),
    map,
    andThen: (self, next) => effect(async () => { await runEffect(self); return runEffect(next); }),
    match: (self, handlers) => effect(async () => {
      try {
        return handlers.onSuccess(await runEffect(self));
      } catch (error) {
        return handlers.onFailure(error);
      }
    }),
    gen,
    fn: (body) => (...args) => gen(() => body(...args)),
    logInfo: (message) => done("Effect.logInfo", undefined, message),
    logWarning: (message) => done("Effect.logWarning", undefined, message),
  };

  const optionGlobal: typeof Option = {
    isNone: (o): o is Option.None => o._tag === "None",
    isSome: (o): o is Option.Some<never> => o._tag === "Some",
    getOrElse: (o, onNone) => (o._tag === "Some" ? o.value : onNone()),
    getOrNull: (o) => (o._tag === "Some" ? o.value : null),
    map: (o, f) => (o._tag === "Some" ? some(f(o.value)) : none),
  };

  const schemaGlobal: typeof Schema = {
    String: { Type: "" }, Number: { Type: 0 }, Boolean: { Type: false }, Void: { Type: undefined }, Null: NULL_SCHEMA,
    Struct: unused("Schema.Struct"), Array: unused("Schema.Array"), Literals: unused("Schema.Literals"),
    NullOr: unused("Schema.NullOr"), Record: unused("Schema.Record"), optional: unused("Schema.optional"),
    decodeUnknownSync: unused("Schema.decodeUnknownSync"),
  };

  const tryEffect = <A>(run: () => Promise<A>): Effect.Effect<T3Types.StepTry<A>> =>
    effect(async () => {
      try {
        return { outcome: "done", value: await run() };
      } catch (error) {
        return { outcome: "failed", reason: error instanceof Error ? error.message : String(error) };
      }
    });

  const step = Object.assign(
    <A>(name: string, options: T3Types.StepOptions<A>, body: Effect.Effect<A>): Effect.Effect<A> => {
      record("T3.step", name, options);
      return effect(() => runEffect(body));
    },
    {
      try: <A>(name: string, options: T3Types.StepOptions<A>, body: Effect.Effect<A>): Effect.Effect<T3Types.StepTry<A>> => {
        record("T3.step.try", name, options);
        return tryEffect(() => runEffect(body));
      },
    },
  );

  const agent = Object.assign(unused("T3.agent"), {
    try: <A>(name: string, options: T3Types.AgentOptions): Effect.Effect<T3Types.AgentTry<A>> =>
      done("T3.agent.try", script.agent as T3Types.AgentTry<A>, name, options),
  }) as unknown as T3Types.AgentFn;

  const cells = new Map<string, Option.Option<unknown>>();
  const entry = <A>(key: string, schema: Schema.Schema<A>): T3Types.StoreEntry<A> => {
    record("T3.store.entry", key, schema);
    const current = (): Option.Option<A> => (cells.get(key) ?? none) as Option.Option<A>;
    return {
      get: effect(async () => current()),
      set: (value) => effect(async () => { cells.set(key, some(value)); }),
      update: (f) => effect(async () => {
        const next = f(current());
        if (next !== undefined) cells.set(key, some(next));
        return current();
      }),
      delete: effect(async () => { cells.delete(key); }),
    };
  };

  const t3Global: typeof T3 = {
    workflow: unused("T3.workflow"),
    step,
    agent,
    ask: (name, options) => done("T3.ask", script.answer, name, options),
    wait: (name, options) => done("T3.wait", script.waited as Option.Option<never>, name, options),
    sleep: (name, duration) => done("T3.sleep", undefined, name, duration),
    title: (text) => done("T3.title", undefined, text),
    tags: (values) => done("T3.tags", undefined, values),
    stop: (reason) => {
      record("T3.stop", reason);
      return effect(async () => { throw new StoppedRun(reason); });
    },
    skip: (reason) => {
      record("T3.skip", reason);
      return effect(async () => { throw new SkippedRun(reason); });
    },
    store: { entry, entries: unused("T3.store.entries") },
    signalAll: (address, value) => done("T3.signalAll", script.signalled, address, value),
    runs: (filter) => done("T3.runs", script.runs, filter),
    start: unused("T3.start"),
    pullRequests: {
      act: (pr, action, options) => done("T3.pullRequests.act", undefined, pr, action, options),
      wait: (name, pr, options) => done("T3.pullRequests.wait", script.standing, name, pr, options),
    },
    every: unused("T3.every"),
    Tick: { Type: { scheduledAt: "" } },
  };

  const scheduleGlobal: typeof Schedule = {
    exponential: (base) => {
      record("Schedule.exponential", base);
      return { exponential: base };
    },
  };

  return { globals: { T3: t3Global, Effect: effectGlobal, Option: optionGlobal, Schema: schemaGlobal, Schedule: scheduleGlobal }, calls, script };
};
