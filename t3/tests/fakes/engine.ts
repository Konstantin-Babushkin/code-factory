// A fake of the engine port (lib/ports/engine.ts) that runs a pipeline body the way T3 does: deterministic, every
// step journaled by name and kind, the body replayed from the top after a restart, a completed step never run
// twice. A scenario scripts what the outside world answers (agents, asks, waits, pull-request checks) and reads
// the observable result: the run's outcome, the journal, the store, what was asked.
import type { JournaledMerge } from "../../workflows/lib/ports/github.ts";
import type {
  AgentOptions, AgentTry, Answer, AskOptions, Eff, Engine, Flow, PullRequestEffects, PullRequestRef, PullRequestStanding,
  RunInfo, Sch, StepRetry, StepTry, StoreEntry, Thread,
} from "../../workflows/lib/ports/engine.ts";

export type JournalKind = "step" | "agent" | "ask" | "wait" | "sleep";
export type JournalEntry = { readonly name: string; readonly kind: JournalKind; readonly value: unknown };

// Ends the run as T3's `stop` does.
export class Stopped extends Error {}
// Ends the run as T3's `skip` does.
export class Skipped extends Error {}
// The script gave no answer: the run waits there (a person has not answered yet).
export class Blocked extends Error {}
// A simulated restart of the server.
class Crash extends Error {}
export const BLOCK = Symbol("block");

export type CrashPoint = {
  readonly at: string;
  // after-effect: the step's side effect happened, the result was not journaled (T3 re-runs the step);
  // after-journal: the step is complete, the server dies before the next one.
  readonly when: "after-effect" | "after-journal";
};

// What `pullRequests.wait(..., until checks)` returns for the wait `name` (null = timed out; BLOCK = it never returns).
export interface ChecksScript {
  standing(name: string, pr: PullRequestRef): PullRequestStanding | null | typeof BLOCK;
}

export type EngineScript = {
  agent(name: string, options: AgentOptions<unknown>): AgentTry<unknown> | typeof BLOCK;
  ask(name: string, options: AskOptions): Answer | null | typeof BLOCK;
  wait(name: string): boolean | typeof BLOCK;
};

export class FakeClock {
  private ms: number;
  constructor(startIso = "2026-11-27T10:00:00.000Z") {
    this.ms = Date.parse(startIso);
  }
  now = (): number => this.ms;
  advanceMinutes(minutes: number): void {
    this.ms += minutes * 60000;
  }
}

export const minutesOf = (duration: string): number => {
  const m = /^(\d+)\s*(minute|minutes|hour|hours|day|days)$/.exec(duration);
  if (!m) throw new Error(`fake engine: cannot read duration "${duration}"`);
  const n = Number(m[1]);
  return m[2].startsWith("minute") ? n : m[2].startsWith("hour") ? n * 60 : n * 1440;
};

export type RunOutcome = {
  readonly status: "completed" | "stopped" | "skipped" | "failed" | "waiting" | "cancelled";
  readonly result?: unknown;
  readonly reason?: string;
  readonly waitingOn?: string;
  readonly restarts: number;
};

const MAX_JOURNAL = 2000;
const isSentinel = (err: unknown): boolean => err instanceof Stopped || err instanceof Skipped || err instanceof Blocked || err instanceof Crash;

export class Fx<A> implements Eff<A> {
  readonly exec: () => Promise<A>;
  constructor(exec: () => Promise<A>) {
    this.exec = exec;
  }
  // Like an Effect on the real runtime: the iterator is single-shot and not itself iterable, so `yield*` over it throws
  // (T-0238); only `yield*` over the effect itself, or over a generator, works.
  [Symbol.iterator](): Generator<Eff<unknown>, A, unknown> {
    let isDone = false;
    const single = {
      next: (resume: unknown): IteratorResult<Eff<unknown>, A> => {
        if (isDone) return { done: true, value: resume as A };
        isDone = true;
        return { done: false, value: this };
      },
      return: (value: A): IteratorResult<Eff<unknown>, A> => ({ done: true, value }),
      throw: (error: unknown): IteratorResult<Eff<unknown>, A> => {
        throw error;
      },
    };
    return single as unknown as Generator<Eff<unknown>, A, unknown>;
  }
}

// Runs a flow made of `Fx` effects to its result. A failed effect ends the flow: it is NOT thrown into the generator,
// so a try/catch around `yield*` never sees it, as on T3 0.1.12 (docs/design/cf-ports.md, refused `act`). Only
// `attempt` and `stepTry` turn a failure into data.
export const driveFlow = async <A>(flow: Flow<A>): Promise<A> => {
  let r = flow.next();
  while (!r.done) r = flow.next(await (r.value as Fx<unknown>).exec());
  return r.value;
};

export class FakeEngine {
  readonly journal: JournalEntry[] = [];
  readonly store = new Map<string, unknown>();
  readonly signals: string[] = [];
  readonly logs: string[] = [];
  readonly asked: { readonly name: string; readonly title: string; readonly options: AskOptions }[] = [];
  readonly agentCalls: { readonly name: string; readonly brief: string; readonly options: AgentOptions<unknown> }[] = [];
  readonly waitCalls: { readonly name: string; readonly channel: string; readonly timeout: string }[] = [];
  readonly sleeps: { readonly name: string; readonly duration: string }[] = [];
  readonly otherRuns: RunInfo[] = [];
  // The name of every try of a `stepTry` body, in order: a retry shows as the same name again.
  readonly bodyRuns: string[] = [];
  runTags: ReadonlyArray<string> = [];
  runTitle = "";
  restarts = 0;
  crash: CrashPoint | null = null;
  // A run that would wait there (nobody answered, no agent result yet) is cancelled instead: T3 then runs the end hook.
  cancelWhenBlocked = false;
  private seen = new Set<string>();
  private current: RunInfo = { id: "", status: "running", tags: [] };

  private readonly script: EngineScript;
  private readonly checks: ChecksScript;
  private readonly clock: FakeClock;

  constructor(script: EngineScript, checks: ChecksScript, clock: FakeClock) {
    this.script = script;
    this.checks = checks;
    this.clock = clock;
  }

  private drive = <A>(flow: Flow<A>): Promise<A> => driveFlow(flow);

  // The journaled primitive every named step, agent, ask, wait and sleep goes through.
  private async journaled(name: string, kind: JournalKind, produce: () => Promise<unknown>): Promise<unknown> {
    if (this.seen.has(name)) throw new Error(`step name "${name}" used twice in one run`);
    this.seen.add(name);
    const hit = this.journal.find((j) => j.name === name);
    if (hit) {
      if (hit.kind !== kind) throw new Error(`step "${name}" was a ${hit.kind}, now a ${kind}`);
      return hit.value;
    }
    if (this.journal.length >= MAX_JOURNAL) throw new Error("runaway run: journal limit");
    const value = await produce();
    if (this.crash?.at === name && this.crash.when === "after-effect") {
      this.crash = null;
      throw new Crash();
    }
    this.journal.push({ name, kind, value });
    if (this.crash?.at === name && this.crash.when === "after-journal") {
      this.crash = null;
      throw new Crash();
    }
    return value;
  }

  private tried = async <A>(body: () => Flow<A>, retry?: StepRetry, name = ""): Promise<StepTry<A>> => {
    for (let attempt = 1; ; attempt++) {
      this.bodyRuns.push(name);
      try {
        return { outcome: "done", value: await this.drive(body()) };
      } catch (err) {
        if (isSentinel(err)) throw err;
        if (retry === undefined || attempt > retry.times) return { outcome: "failed", reason: err instanceof Error ? err.message : String(err) };
        this.clock.advanceMinutes(retry.seconds * 2 ** (attempt - 1) / 60);
      }
    }
  };

  private thread = (name: string): Thread => ({ name }) as unknown as Thread;

  readonly engine: Engine = {
    step: <A>(name: string, _returns: Sch<A>, body: () => Flow<A>) =>
      new Fx(() => this.journaled(name, "step", () => this.drive(body())) as Promise<A>),
    stepTry: <A>(name: string, _returns: Sch<A>, body: () => Flow<A>, options?: { readonly retry?: StepRetry }) =>
      new Fx(() => this.journaled(name, "step", () => this.tried(body, options?.retry, name)) as Promise<StepTry<A>>),
    attempt: <A>(body: () => Flow<A>) => new Fx(() => this.tried(body)),
    agentTry: <A>(name: string, options: AgentOptions<A>) =>
      new Fx(() => this.journaled(name, "agent", async () => {
        this.agentCalls.push({ name, brief: options.brief, options });
        const res = this.script.agent(name, options);
        if (res === BLOCK) throw new Blocked(name);
        return res.outcome === "done" ? { ...res, thread: res.thread ?? this.thread(name) } : res;
      }) as Promise<AgentTry<A>>),
    ask: (name, options) =>
      new Fx(() => this.journaled(name, "ask", async () => {
        this.asked.push({ name, title: options.title, options });
        const res = this.script.ask(name, options);
        if (res === BLOCK) throw new Blocked(name);
        if (res === null) this.clock.advanceMinutes(minutesOf(options.timeout));
        return res;
      }) as Promise<Answer | null>),
    wait: (name, options) =>
      new Fx(() => this.journaled(name, "wait", async () => {
        this.waitCalls.push({ name, channel: options.channel, timeout: options.timeout });
        const res = this.script.wait(name);
        if (res === BLOCK) throw new Blocked(name);
        if (!res) this.clock.advanceMinutes(minutesOf(options.timeout));
        return res;
      }) as Promise<boolean>),
    sleep: (name, duration) =>
      new Fx(() => this.journaled(name, "sleep", async () => {
        this.sleeps.push({ name, duration });
        this.clock.advanceMinutes(minutesOf(duration));
      }) as Promise<void>),
    title: (text) => new Fx(async () => {
      this.runTitle = text;
    }),
    tags: (values) => new Fx(async () => {
      this.runTags = values;
      this.current = { ...this.current, tags: values };
    }),
    stop: (reason) => new Fx<never>(async () => {
      throw new Stopped(reason);
    }),
    skip: (reason) => new Fx<never>(async () => {
      throw new Skipped(reason);
    }),
    logInfo: (message) => new Fx(async () => {
      this.logs.push(message);
    }),
    promise: (run) => new Fx(run),
    store: {
      entry: <A>(key: string): StoreEntry<A> => ({
        get: new Fx(async () => (this.store.get(key) as A | undefined) ?? null),
        set: (value) => new Fx(async () => {
          this.store.set(key, value);
        }),
        update: (f) => new Fx(async () => {
          const next = f((this.store.get(key) as A | undefined) ?? null);
          this.store.set(key, next);
          return next;
        }),
      }),
    },
    signalAll: (channel) => new Fx(async () => {
      this.signals.push(channel);
      return 0;
    }),
    runs: (workflow) => new Fx(async () => (workflow === "cf" ? [this.current, ...this.otherRuns] : [])),
  };

  // The checks wait of T3.pullRequests, journaled by name like T3 does; the GitHub fake's waitForChecks goes through it.
  readonly pullRequests: Pick<PullRequestEffects, "waitForChecks"> = {
    waitForChecks: (name, pr) =>
      new Fx(() => this.journaled(name, "wait", async () => {
        const res = this.checks.standing(name, pr);
        if (res === BLOCK) throw new Blocked(name);
        return res;
      }) as Promise<PullRequestStanding | null>),
  };

  // What T3 does with a workflow: run the body, replay it from the top after a restart, then the end hook.
  async runWorkflow<A>(
    id: string,
    body: () => Flow<A>,
    onEnd: (outcome: string) => Flow<void>,
  ): Promise<RunOutcome> {
    this.current = { id, status: "running", tags: [] };
    for (;;) {
      this.seen = new Set();
      try {
        const result = await this.drive(body());
        await this.end("completed", onEnd);
        return { status: "completed", result, restarts: this.restarts };
      } catch (err) {
        if (err instanceof Crash) {
          this.restarts++;
          continue;
        }
        if (err instanceof Blocked && this.cancelWhenBlocked) {
          await this.end("cancelled", onEnd);
          return { status: "cancelled", waitingOn: err.message, restarts: this.restarts };
        }
        if (err instanceof Blocked) return { status: "waiting", waitingOn: err.message, restarts: this.restarts };
        if (err instanceof Stopped) {
          await this.end("stopped", onEnd);
          return { status: "stopped", reason: err.message, restarts: this.restarts };
        }
        if (err instanceof Skipped) {
          await this.end("skipped", onEnd);
          return { status: "skipped", reason: err.message, restarts: this.restarts };
        }
        await this.end("failed", onEnd);
        return { status: "failed", reason: err instanceof Error ? err.message : String(err), restarts: this.restarts };
      }
    }
  }

  private async end(outcome: string, onEnd: (outcome: string) => Flow<void>): Promise<void> {
    this.current = { ...this.current, status: outcome };
    this.seen = new Set();
    await this.drive(onEnd(outcome));
  }

  // The ordered step names and kinds of the journal: what a snapshot compares.
  stepNames(): string[] {
    return this.journal.map((j) => `${j.name}:${j.kind}`);
  }
}

// An engine with nothing scripted, for code that only needs journaled steps (a port's contract, a unit test).
export const bareEngine = (): FakeEngine =>
  new FakeEngine({ agent: () => BLOCK, ask: () => BLOCK, wait: () => BLOCK }, { standing: () => BLOCK }, new FakeClock());
// The fake engine ignores result schemas.
export const NO_SCHEMAS = { void: {} as Sch<void>, mergeVerdict: {} as Sch<JournaledMerge> };
