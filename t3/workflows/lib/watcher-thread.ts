// What one cf-watcher tick does with the shift's thread (L64): look at the thread the store names, then start, wake or
// leave it. The decision is policy.ts (`threadAction`); this file does the thread I/O in that order and says what to
// keep in the store. It never waits for the watcher's turn. The store read/write stays in cf-watcher.ts (the T3 store is
// an Effect there), so this runs on fakes in t3/tests/watcher-thread.test.ts. Policy comes in as an argument: a static runtime
// import of policy.ts would be served from the T3 module cache (see watch.ts).
import type { T3CliPort, ThreadShowResult } from "./ports/t3cli.ts";
import type * as PolicyModule from "./policy.ts";
import type { ActiveShift, ThreadSighting } from "./policy.ts";

export type ShiftThreadTick = {
  readonly shift: ActiveShift;
  readonly at: string;
  readonly project: string;
  readonly model: { readonly instanceId: string; readonly model: string };
  // The id stored for this shift, null when there is none.
  readonly storedThread: string | null;
};

// started / restarted: a new thread, `keep` is its id (the store key is written). woke: the stored thread got the wake.
// busy: the thread is in a turn, nothing sent (a normal tick). skipped: the thread cannot be read, nothing sent. failed: the thread could not be started or written to.
export type ShiftThreadOutcome = {
  readonly kind: "started" | "woke" | "restarted" | "busy" | "skipped" | "failed";
  readonly keep: string | null;
  readonly text: string;
};

export type ShiftThreadDeps = {
  readonly t3cli: Pick<T3CliPort, "startThread" | "showThread" | "sendThread">;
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

  if (action === "skip-busy") return { kind: "busy", keep: null, text: `thread ${storedThread} is in a turn; no wake sent` };
  if (action === "skip-unreadable") {
    const reason = shown !== null && !shown.ok ? policy.tail(shown.reason, 200) : "";
    return { kind: "skipped", keep: null, text: `thread ${storedThread} cannot be read, not replaced: ${reason}` };
  }
  if (action === "wake" && storedThread !== null) {
    const sent = await deps.t3cli.sendThread(storedThread, policy.watcherWakeMessage(at));
    return sent.ok
      ? { kind: "woke", keep: null, text: `woke thread ${storedThread}` }
      : { kind: "failed", keep: null, text: `cannot wake thread ${storedThread}: ${policy.tail(sent.reason, 200)}` };
  }
  const started = await deps.t3cli.startThread({
    project: tick.project, title: policy.watcherThreadTitle(shift), message: policy.watcherStartBrief(shift, at), model: tick.model,
  });
  if (!started.ok) return { kind: "failed", keep: null, text: `cannot start the thread of ${where}: ${policy.tail(started.reason, 200)}` };
  const restarted = action === "restart";
  return {
    kind: restarted ? "restarted" : "started", keep: started.threadId,
    text: `${restarted ? "restarted" : "started"} thread ${started.threadId} for ${where}`,
  };
};

// The outcome is logged here, once, with the thread id: a started thread whose id the store then fails to keep is found in the log.
export const tendShiftThread = async (deps: ShiftThreadDeps, tick: ShiftThreadTick): Promise<ShiftThreadOutcome> => {
  const outcome = await tend(deps, tick);
  deps.log(`cf-watcher: shift ${tick.shift.name} ${tick.shift.date}: ${outcome.kind}: ${outcome.text}`);
  return outcome;
};
