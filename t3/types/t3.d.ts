// The globals T3 injects into workflow files (T3, Effect, Schema, Option). Shapes are only what cf.ts
// uses, taken from .ai_skills/t3-workflows/SKILL.md (T3 0.1.12); T3 itself ships no types.
// A T3 bump that changes one of these shapes shows up as a tsc error in `make verify`.

declare namespace Option {
  interface None {
    readonly _tag: "None";
  }
  interface Some<A> {
    readonly _tag: "Some";
    readonly value: A;
  }
  type Option<A> = None | Some<A>;
  function isNone<A>(o: Option<A>): o is None;
  function isSome<A>(o: Option<A>): o is Some<A>;
  function getOrElse<A, B>(o: Option<A>, onNone: () => B): A | B;
  function getOrNull<A>(o: Option<A>): A | null;
  function map<A, B>(o: Option<A>, f: (a: A) => B): Option<B>;
}

declare namespace Schema {
  interface Schema<A> {
    readonly Type: A;
  }
  interface Optional<A> extends Schema<A> {
    readonly isOptional: true;
  }
  type Fields = { readonly [key: string]: Schema<unknown> };
  type OptionalKeys<F extends Fields> = { [K in keyof F]: F[K] extends Optional<unknown> ? K : never }[keyof F];
  type StructType<F extends Fields> = {
    readonly [K in Exclude<keyof F, OptionalKeys<F>>]: F[K]["Type"];
  } & {
    readonly [K in OptionalKeys<F>]?: F[K]["Type"];
  };

  const String: Schema<string>;
  const Number: Schema<number>;
  const Boolean: Schema<boolean>;
  const Void: Schema<void>;
  const Null: Schema<null>;
  function Struct<const F extends Fields>(fields: F): Schema<StructType<F>>;
  function Array<A>(item: Schema<A>): Schema<ReadonlyArray<A>>;
  function Literals<const L extends ReadonlyArray<string>>(values: L): Schema<L[number]>;
  function NullOr<A>(item: Schema<A>): Schema<A | null>;
  function Record<V>(key: Schema<string>, value: Schema<V>): Schema<{ [key: string]: V }>;
  function optional<A>(item: Schema<A>): Optional<A>;
  // Throws a SchemaError (an Error) when the input does not match.
  function decodeUnknownSync<A>(schema: Schema<A>): (input: unknown) => A;
}

// Retry schedules; only `exponential` (the wait of the first retry, doubling) is used. Opaque to cf: it goes to `step`'s `retry`.
declare namespace Schedule {
  function exponential(base: string): unknown;
}

declare namespace Effect {
  interface Effect<A> {
    [Symbol.iterator](): Generator<Effect<unknown>, A, unknown>;
    pipe<B>(f: (self: Effect<A>) => B): B;
  }
  function succeed<A>(value: A): Effect<A>;
  function sync<A>(thunk: () => A): Effect<A>;
  function promise<A>(thunk: () => Promise<A>): Effect<A>;
  function die(defect: unknown): Effect<never>;
  function map<A, B>(self: Effect<A>, f: (a: A) => B): Effect<B>;
  function map<A, B>(f: (a: A) => B): (self: Effect<A>) => Effect<B>;
  function andThen<A, B>(self: Effect<A>, next: Effect<B>): Effect<B>;
  // Maps an effect's failure and its success to values: the only way a body catches a failing T3 effect (a refused
  // `pullRequests.act`); a try/catch around `yield*` does not (probed on T3 0.1.12, docs/design/cf-ports.md).
  function match<A, B, C>(
    self: Effect<A>,
    handlers: { readonly onFailure: (error: unknown) => B; readonly onSuccess: (value: A) => C },
  ): Effect<B | C>;
  function gen<A>(body: () => Generator<Effect<unknown>, A, unknown>): Effect<A>;
  function fn<A, Args extends ReadonlyArray<unknown>>(
    body: (...args: Args) => Generator<Effect<unknown>, A, unknown>,
  ): (...args: Args) => Effect<A>;
  function logInfo(message: string): Effect<void>;
  function logWarning(message: string): Effect<void>;
}

declare namespace T3Types {
  interface Thread {
    readonly threadBrand: unique symbol;
  }
  interface ModelRef {
    readonly instanceId: string;
    readonly model: string;
    readonly options?: ReadonlyArray<{ readonly id: string; readonly value: unknown }>;
  }
  type Workspace =
    | { readonly type: "root" }
    | {
        readonly type: "worktree";
        readonly baseRef: string;
        readonly branch?: string;
        readonly startFromOrigin?: boolean;
      };
  interface AgentOptions {
    readonly brief: string;
    readonly project?: string;
    readonly thread?: Thread;
    readonly returns?: Schema.Schema<unknown>;
    readonly model?: ModelRef;
    readonly workspace?: Workspace;
    readonly runtimeMode?: "full-access" | "auto" | "auto-accept-edits" | "approval-required";
    readonly interactionMode?: "default" | "plan";
    readonly title?: string;
    readonly timeout?: string;
    readonly quiet?: string;
  }
  type AgentResult<A> = { readonly value: A; readonly thread: Thread };
  type AgentTry<A> =
    | { readonly outcome: "done"; readonly value: A; readonly thread: Thread }
    | { readonly outcome: "failed"; readonly reason: string; readonly thread?: Thread };
  type StepTry<A> =
    | { readonly outcome: "done"; readonly value: A }
    | { readonly outcome: "failed"; readonly reason: string };
  interface StepOptions<A> {
    readonly returns: Schema.Schema<A>;
    readonly retry?: { readonly times: number; readonly schedule: unknown };
  }
  interface Choice {
    readonly value: string;
    readonly description?: string;
    readonly requireReason?: boolean;
  }
  interface AskOptions {
    readonly title: string;
    readonly choices: ReadonlyArray<string | Choice>;
    readonly kind?: string;
    readonly data?: unknown;
    readonly links?: ReadonlyArray<{ readonly label: string; readonly url: string }>;
    readonly timeout?: string;
  }
  interface Answer {
    readonly choice: string;
    readonly reason?: string;
  }
  interface WaitOptions<A> {
    readonly returns: Schema.Schema<A>;
    readonly timeout?: string;
    readonly channel?: string;
  }
  interface Run {
    readonly id: string;
    readonly workflow: string;
    readonly key: string | null;
    readonly title: string;
    readonly status: string;
    readonly detail: string | null;
    readonly tags: ReadonlyArray<string>;
    readonly startedAt: string;
    readonly endedAt: string | null;
  }
  interface RunFilter {
    readonly workflow?: string | WorkflowHandle<never>;
    readonly status?: string;
    readonly keyPrefix?: string;
    readonly kind?: string;
    readonly tag?: string;
  }
  interface WorkflowHandle<P> {
    readonly payloadBrand: P;
  }
  interface Trigger {
    readonly triggerBrand: unique symbol;
  }
  interface WorkflowOptions<P> {
    readonly version: number;
    readonly payload: Schema.Schema<P>;
    readonly triggers?: ReadonlyArray<Trigger>;
    readonly asks?: { readonly [kind: string]: string };
    readonly onEnd?: (
      payload: P,
      end: { readonly id: string; readonly outcome: string; readonly reason?: string },
    ) => Effect.Effect<unknown>;
  }
  interface StoreEntry<A> {
    readonly get: Effect.Effect<Option.Option<A>>;
    set(value: A): Effect.Effect<void>;
    update(f: (current: Option.Option<A>) => A | undefined): Effect.Effect<Option.Option<A>>;
    readonly delete: Effect.Effect<void>;
  }
  interface PullRequestRef {
    readonly project: string;
    readonly url: string;
  }
  interface PullRequestStanding {
    readonly state: string;
    readonly checks: "passing" | "failing" | "pending" | "none";
    readonly mergeability: string;
    readonly url: string;
  }
  interface StepFn {
    <A>(name: string, options: StepOptions<A>, effect: Effect.Effect<NoInfer<A>>): Effect.Effect<A>;
    try<A>(name: string, options: StepOptions<A>, effect: Effect.Effect<NoInfer<A>>): Effect.Effect<StepTry<A>>;
  }
  interface AgentFn {
    <A = string>(name: string, options: AgentOptions & { readonly returns?: Schema.Schema<A> }): Effect.Effect<AgentResult<A>>;
    try<A = string>(
      name: string,
      options: AgentOptions & { readonly returns?: Schema.Schema<A> },
    ): Effect.Effect<AgentTry<A>>;
  }
}

declare const T3: {
  workflow<P>(
    name: string,
    options: T3Types.WorkflowOptions<P>,
    body: (payload: P, run: { readonly id: string }) => Effect.Effect<unknown>,
  ): T3Types.WorkflowHandle<P>;
  readonly step: T3Types.StepFn;
  readonly agent: T3Types.AgentFn;
  ask(name: string, options: T3Types.AskOptions): Effect.Effect<Option.Option<T3Types.Answer>>;
  wait<A>(name: string, options: T3Types.WaitOptions<A>): Effect.Effect<Option.Option<A>>;
  sleep(name: string, duration: string): Effect.Effect<void>;
  title(text: string): Effect.Effect<void>;
  tags(values: ReadonlyArray<string>): Effect.Effect<void>;
  stop(reason: string): Effect.Effect<never>;
  skip(reason: string): Effect.Effect<never>;
  readonly store: {
    entry<A>(key: string, schema: Schema.Schema<A>): T3Types.StoreEntry<A>;
    entries<A>(
      prefix: string,
      schema: Schema.Schema<A>,
    ): Effect.Effect<ReadonlyArray<{ readonly key: string; readonly value: A }>>;
  };
  signalAll(address: { readonly channel: string; readonly workflow?: string }, value: unknown): Effect.Effect<number>;
  runs(filter: T3Types.RunFilter): Effect.Effect<ReadonlyArray<T3Types.Run>>;
  start<P>(
    workflow: T3Types.WorkflowHandle<P>,
    payload: P,
    options: { readonly key: string },
  ): Effect.Effect<{ readonly runId: string }>;
  readonly pullRequests: {
    act(
      pr: T3Types.PullRequestRef,
      action: "ready" | "merge" | "close" | "revert" | "update-branch",
      options?: { readonly mergeMethod?: string },
    ): Effect.Effect<void>;
    wait(
      name: string,
      pr: T3Types.PullRequestRef,
      options: { readonly until: "checks" | "merged" | "closed"; readonly timeout?: string },
    ): Effect.Effect<Option.Option<T3Types.PullRequestStanding>>;
  };
  every(interval: string): T3Types.Trigger;
  readonly Tick: Schema.Schema<{ readonly scheduledAt: string }>;
};
