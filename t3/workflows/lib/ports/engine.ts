// The engine port (cf-ports task 3, L59): everything lib/pipeline.ts needs from the T3 workflow engine, as
// plain typed values. Types only, so it has no runtime import and is never served stale from the T3 module cache.
// The real adapter (ports/engine-t3.ts) maps these onto the injected globals and stops T3's shapes there
// (Option becomes null, Schema stays opaque); the fake (t3/tests/fakes/engine.ts) runs the same flows in memory.

// An effect the engine runs. A pipeline flow reads one with `yield*`; what it yields is the engine's own business.
export interface Eff<A> {
  [Symbol.iterator](): Generator<Eff<unknown>, A, unknown>;
}
export type Flow<A> = Generator<Eff<unknown>, A, unknown>;

// A result schema, built by the adapter side and passed through the pipeline untouched.
export interface Sch<A> {
  readonly Type: A;
}

export interface Thread {
  readonly threadBrand: unique symbol;
}

export type ModelRef = { readonly instanceId: string; readonly model: string };
export type Workspace = {
  readonly type: "worktree";
  readonly baseRef: string;
  readonly branch?: string;
  readonly startFromOrigin?: boolean;
};
export type AgentOptions<A> = {
  readonly brief: string;
  readonly returns: Sch<A>;
  readonly project?: string;
  readonly thread?: Thread;
  readonly model?: ModelRef;
  readonly workspace?: Workspace;
  readonly runtimeMode?: "full-access";
  readonly title?: string;
  readonly timeout?: string;
};
export type AgentTry<A> =
  | { readonly outcome: "done"; readonly value: A; readonly thread: Thread }
  | { readonly outcome: "failed"; readonly reason: string; readonly thread?: Thread };
export type StepTry<A> =
  | { readonly outcome: "done"; readonly value: A }
  | { readonly outcome: "failed"; readonly reason: string };

export type StepRetry = { readonly times: number; readonly seconds: number };

export type Choice = { readonly value: string; readonly description: string; readonly requireReason?: boolean };
export type AskOptions = {
  readonly title: string;
  readonly kind: string;
  readonly choices: ReadonlyArray<Choice>;
  readonly data: unknown;
  readonly timeout: string;
  readonly links?: ReadonlyArray<{ readonly label: string; readonly url: string }>;
};
export type Answer = { readonly choice: string; readonly reason?: string };

export type RunInfo = { readonly id: string; readonly status: string; readonly tags: ReadonlyArray<string> };

// null = no value yet; `update` writes what `f` returns and gives back the new value.
export interface StoreEntry<A> {
  readonly get: Eff<A | null>;
  set(value: A): Eff<void>;
  update(f: (current: A | null) => A): Eff<A | null>;
}

export type PullRequestRef = { readonly project: string; readonly url: string };
export type PullRequestStanding = { readonly state: string; readonly checks: string };
export type PullRequestAction = "ready" | "merge" | "close" | "revert";

// What T3.pullRequests offers inside a workflow (T3 0.1.12 types only `act` and `wait`). Only ports/github.ts calls
// these; the pipeline goes through the GitHub port. A refused `act` is an engine failure: a step body that must
// treat it as data runs under `stepTry`, or under `attempt` inside a step.
export interface PullRequestEffects {
  act(pr: PullRequestRef, action: PullRequestAction, options?: { readonly mergeMethod?: string }): Eff<void>;
  // null = the wait timed out.
  waitForChecks(name: string, pr: PullRequestRef, timeout: string): Eff<PullRequestStanding | null>;
}

export interface Engine {
  // Journaled code step: `body` runs once, its result is what a replay returns.
  step<A>(name: string, returns: Sch<A>, body: () => Flow<A>): Eff<A>;
  // Like `step`, but a failure of the body is a value. With `retry` the body runs up to `times` more times first, waiting
  // `seconds`, then twice that, and so on, between tries; only the last failure is the value.
  stepTry<A>(name: string, returns: Sch<A>, body: () => Flow<A>, options?: { readonly retry?: StepRetry }): Eff<StepTry<A>>;
  // Runs `body` inside the current step and gives its failure back as a value: a T3 effect that fails inside it (a refused
  // `pullRequests.act`) is `failed` with the message, the step goes on. A try/catch in the flow does not catch such a
  // failure on the real runtime. Only inside a step body.
  attempt<A>(body: () => Flow<A>): Eff<StepTry<A>>;
  agentTry<A>(name: string, options: AgentOptions<A>): Eff<AgentTry<A>>;
  // null = nobody answered within the timeout.
  ask(name: string, options: AskOptions): Eff<Answer | null>;
  // true = a signal on `channel` woke it, false = the timeout.
  wait(name: string, options: { readonly channel: string; readonly timeout: string }): Eff<boolean>;
  sleep(name: string, duration: string): Eff<void>;
  title(text: string): Eff<void>;
  tags(values: ReadonlyArray<string>): Eff<void>;
  stop(reason: string): Eff<never>;
  // Ends the run as `skipped`: run lists leave it out unless asked. For a tick that has nothing to show and no reason to be seen.
  skip(reason: string): Eff<never>;
  logInfo(message: string): Eff<void>;
  // Runs a promise-returning dependency inside the engine (only ever inside a step or the end hook).
  promise<A>(run: () => Promise<A>): Eff<A>;
  store: { entry<A>(key: string, schema: Sch<A>): StoreEntry<A> };
  signalAll(channel: string): Eff<number>;
  runs(workflow: string): Eff<ReadonlyArray<RunInfo>>;
}
