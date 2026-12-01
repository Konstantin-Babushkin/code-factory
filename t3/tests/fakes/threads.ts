// The agent threads of a scenario run, as T3 would report them: the fake t3 CLI lists the run's journal steps and the
// threads' states, the fake ender ends a working thread the way `t3_thread_interrupt` with `stop` does. `end` runs the real
// composition (lib/run-threads.ts), so a scenario shows what the end hook did to the threads, not what a stub says.
import * as policy from "../../workflows/lib/policy.ts";
import type { RunThreads } from "../../workflows/lib/pipeline.ts";
import { endRunThreads } from "../../workflows/lib/run-threads.ts";
import type { ThreadEnd, ThreadEnderPort } from "../../workflows/lib/ports/t3mcp.ts";
import type { T3Run, T3Step, ThreadInfo } from "../../workflows/lib/ports/t3cli.ts";
import type { JournalEntry } from "./engine.ts";
import { FakeT3Cli } from "./t3cli.ts";

export const threadInfo = (status: string): ThreadInfo => ({
  status, hasActiveRun: status === "running" || status === "waiting", pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, messages: [],
});

export class FakeThreadEnder implements ThreadEnderPort {
  readonly ended: Array<{ readonly threadId: string; readonly reason: string }> = [];
  // What the next calls answer, in order; an empty list: the thread is ended.
  answers: ThreadEnd[] = [];
  private readonly onEnded: (threadId: string) => void;
  constructor(onEnded: (threadId: string) => void) {
    this.onEnded = onEnded;
  }
  async endThread(threadId: string, reason: string): Promise<ThreadEnd> {
    this.ended.push({ threadId, reason });
    const answer = this.answers.shift() ?? { kind: "ended" as const };
    if (answer.kind === "ended") this.onEnded(threadId);
    return answer;
  }
}

const runOf = (runId: string): T3Run => ({ runId, workflow: "cf", version: 8, title: "", status: "stopped", detail: null, startedAt: "2026-11-27T10:00:00.000Z", endedAt: null });

export class FakeRunThreads implements RunThreads {
  readonly cli = new FakeT3Cli();
  readonly ender = new FakeThreadEnder((threadId) => this.cli.holdingThread(threadId, threadInfo("completed")));
  private readonly journal: () => ReadonlyArray<JournalEntry>;
  private readonly statusOf: (stepName: string) => string;
  // `statusOf`: the state T3 reports for the thread an agent step opened (by the step's name).
  constructor(journal: () => ReadonlyArray<JournalEntry>, statusOf: (stepName: string) => string) {
    this.journal = journal;
    this.statusOf = statusOf;
  }

  end(runId: string): ReturnType<RunThreads["end"]> {
    const steps: T3Step[] = [];
    for (const entry of this.journal()) {
      const thread = entry.kind === "agent" ? (entry.value as { thread?: { name: string } }).thread : undefined;
      steps.push({ name: entry.name, kind: entry.kind, status: "completed", attempts: 1, threadId: thread?.name ?? null });
      if (thread !== undefined && !this.known.has(thread.name)) {
        this.known.add(thread.name);
        this.cli.holdingThread(thread.name, threadInfo(this.statusOf(entry.name)));
      }
    }
    this.cli.holding([{ run: runOf(runId), steps }]);
    return endRunThreads({ policy, t3cli: this.cli, ender: this.ender }, runId);
  }
  private readonly known = new Set<string>();
}
