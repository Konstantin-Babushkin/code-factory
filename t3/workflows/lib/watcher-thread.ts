// Everything about the shift's thread (L64, L69). `tendShiftThread` is what one cf-watcher tick does with the thread the store names:
// look at it, then wake it, leave it, or say a new one must start. `startShiftThread` is the one place that starts a shift's thread and
// writes its id under the store key, for cf-watcher and for cf-tg alike, under a store lease so a tick and a chat cycle that both find no
// thread start one between them. The decision is policy.ts (`threadAction`). The store goes through the engine port, so both run on fakes
// in t3/tests/watcher-thread.test.ts. Policy comes in as an argument: a static runtime import of policy.ts would be served from the T3
// module cache (see watch.ts).
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { T3CliPort, ThreadShowResult } from "./ports/t3cli.ts";
import type * as PolicyModule from "./policy.ts";
import type { ActiveShift, Lease, ThreadSighting } from "./policy.ts";

export type ShiftThreadTick = {
  readonly shift: ActiveShift;
  readonly at: string;
  // The id stored for this shift, null when there is none.
  readonly storedThread: string | null;
};

// woke: the stored thread got the wake. busy: the thread is in a turn, nothing sent (a normal tick). skipped: the thread cannot be read, nothing sent.
// failed: the thread could not be written to. must-start: no thread (or a gone one, `isRestart`), the caller starts one with `startShiftThread`.
export type ShiftThreadOutcome =
  | { readonly kind: "woke" | "busy" | "skipped" | "failed"; readonly text: string }
  | { readonly kind: "must-start"; readonly isRestart: boolean };

export type ShiftThreadDeps = {
  readonly t3cli: Pick<T3CliPort, "showThread" | "sendThread">;
  readonly log: (line: string) => void;
  readonly policy: typeof PolicyModule;
};

export const sightingOf = (policy: typeof PolicyModule, shown: ThreadShowResult): ThreadSighting =>
  shown.ok ? (policy.isThreadIdle(shown.thread) ? "idle" : "busy") : shown.isMissing ? "gone" : "unreadable";

const tend = async (deps: ShiftThreadDeps, tick: ShiftThreadTick): Promise<ShiftThreadOutcome> => {
  const { shift, at, storedThread } = tick;
  const { policy } = deps;
  const where = `shift ${shift.name} ${shift.date}`;
  const shown = storedThread === null ? null : await deps.t3cli.showThread(storedThread);
  const sighting: ThreadSighting = shown === null ? "none" : sightingOf(policy, shown);
  const action = policy.threadAction(sighting);
  deps.log(`cf-watcher: ${where}: thread ${storedThread ?? "none"} seen ${sighting}, action ${action}`);

  if (action === "skip-busy") return { kind: "busy", text: `thread ${storedThread} is in a turn; no wake sent` };
  if (action === "skip-unreadable") {
    const reason = shown !== null && !shown.ok ? policy.tail(shown.reason, 200) : "";
    return { kind: "skipped", text: `thread ${storedThread} cannot be read, not replaced: ${reason}` };
  }
  if (action === "wake" && storedThread !== null) {
    const sent = await deps.t3cli.sendThread(storedThread, policy.watcherWakeMessage(at));
    return sent.ok
      ? { kind: "woke", text: `woke thread ${storedThread}` }
      : { kind: "failed", text: `cannot wake thread ${storedThread}: ${policy.tail(sent.reason, 200)}` };
  }
  return { kind: "must-start", isRestart: action === "restart" };
};

// The outcome is logged here, once, so a tick that did nothing leaves its reason in the log.
export const tendShiftThread = async (deps: ShiftThreadDeps, tick: ShiftThreadTick): Promise<ShiftThreadOutcome> => {
  const outcome = await tend(deps, tick);
  if (outcome.kind !== "must-start") deps.log(`cf-watcher: shift ${tick.shift.name} ${tick.shift.date}: ${outcome.kind}: ${outcome.text}`);
  return outcome;
};

export type ThreadStartRequest = {
  readonly shift: ActiveShift;
  // Who asks (`cf-watcher`, `cf-tg`): a holder asking again takes its own lease back, so a replayed step is not locked out by its first try.
  readonly holder: string;
  // The id the caller saw under the shift's key before it decided to start (null: none). Another id under the key now means another run started one.
  readonly seen: string | null;
  readonly at: string;
  readonly project: string;
  readonly model: { readonly instanceId: string; readonly model: string };
};

// started: a new thread, its id is now under the key. already-started: the key changed since the caller looked, so another run started the
// thread first; nothing is started. leased: another run holds the lease for the shift; nothing is started, try again later.
export type ThreadStartOutcome =
  | { readonly kind: "started"; readonly threadId: string }
  | { readonly kind: "already-started"; readonly threadId: string }
  | { readonly kind: "leased"; readonly holder: string; readonly until: string }
  | { readonly kind: "failed"; readonly reason: string };

export type ThreadStartDeps = {
  readonly engine: Engine;
  readonly policy: typeof PolicyModule;
  readonly t3cli: Pick<T3CliPort, "startThread">;
  readonly schemas: { readonly string: Sch<string>; readonly lease: Sch<Lease> };
  readonly now: () => number;
};

// A failed start or a crash leaves no key written; the lease is given back at the end of the call, or runs out by itself.
export const startShiftThread = function* (deps: ThreadStartDeps, request: ThreadStartRequest): Flow<ThreadStartOutcome> {
  const { engine, policy } = deps;
  const { shift, holder } = request;
  const where = `shift ${shift.name} ${shift.date}`;
  const leaseEntry = engine.store.entry(policy.watcherThreadLeaseKey(shift), deps.schemas.lease);
  const lease = yield* leaseEntry.update((current) => policy.leaseAfter(current, holder, deps.now(), policy.THREAD_LEASE_MS));
  if (lease !== null && lease.holder !== holder) {
    yield* engine.logInfo(`${holder}: ${where}: ${lease.holder} is starting the thread until ${lease.until}; none started here`);
    return { kind: "leased", holder: lease.holder, until: lease.until };
  }
  const release = function* (): Flow<void> {
    yield* leaseEntry.set(policy.releasedLease(holder, deps.now()));
  };
  const key = engine.store.entry(policy.watcherThreadKey(shift), deps.schemas.string);
  const current = yield* key.get;
  if (current !== null && current !== request.seen) {
    yield* release();
    yield* engine.logInfo(`${holder}: ${where}: thread ${current} was started meanwhile (seen ${request.seen ?? "none"}); none started here`);
    return { kind: "already-started", threadId: current };
  }
  const started = yield* engine.promise(() => deps.t3cli.startThread({
    project: request.project, title: policy.watcherThreadTitle(shift), message: policy.watcherStartBrief(shift, request.at), model: request.model,
  }));
  if (!started.ok) {
    yield* release();
    return { kind: "failed", reason: started.reason };
  }
  yield* key.set(started.threadId);
  yield* release();
  yield* engine.logInfo(`${holder}: ${where}: started thread ${started.threadId}`);
  return { kind: "started", threadId: started.threadId };
};
