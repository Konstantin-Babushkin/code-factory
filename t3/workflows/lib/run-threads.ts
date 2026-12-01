// Ends the agent threads of a run that has ended (T-0251, L76). T3 interrupts an agent step's thread when the step times out
// or the run is cancelled, but a body `stop` after the step ended leaves a thread alone, and a thread whose agent started a
// background task stays `waiting` and starts a new turn when the task exits (a stopped T-0102 kept running `make verify`).
// The thread ids come from the run's own journal (`t3 workflow show`), so no step writes them down. Nothing here throws: every
// failure is a line in the report, because the end hook has other cleanup to do.
import type * as PolicyModule from "./policy.ts";
import type { ThreadEnderPort } from "./ports/t3mcp.ts";
import type { T3CliPort } from "./ports/t3cli.ts";

export type RunThreadsDeps = {
  readonly policy: Pick<typeof PolicyModule, "agentThreadIds" | "threadsToEnd">;
  readonly t3cli: Pick<T3CliPort, "showRun" | "showThread">;
  readonly ender: ThreadEnderPort;
};

// One log line per decision, in the order they were taken.
export type RunThreadsReport = { readonly lines: ReadonlyArray<string> };

export const endRunThreads = async (deps: RunThreadsDeps, runId: string): Promise<RunThreadsReport> => {
  const lines: string[] = [];
  try {
    const shown = await deps.t3cli.showRun(runId);
    if (!shown.ok) return { lines: [`threads of run ${runId} not ended: the journal could not be read: ${shown.reason}`] };
    const ids = deps.policy.agentThreadIds(shown.steps);
    const standings = [];
    for (const threadId of ids) {
      const thread = await deps.t3cli.showThread(threadId, 0);
      if (!thread.ok && !thread.isMissing) lines.push(`thread ${threadId} of run ${runId} not ended: its state could not be read: ${thread.reason}`);
      standings.push({ threadId, status: thread.ok ? thread.thread.status : null });
    }
    const toEnd = new Set(deps.policy.threadsToEnd(standings));
    for (const { threadId, status } of standings) {
      if (!toEnd.has(threadId)) {
        lines.push(`thread ${threadId} of run ${runId} left alone: ${status ?? "unknown"}`);
        continue;
      }
      const end = await deps.ender.endThread(threadId, `run ${runId} ended`);
      lines.push(`thread ${threadId} of run ${runId} (${status}): ${end.kind === "failed" ? `end failed: ${end.reason}` : end.kind}`);
    }
  } catch (error) {
    lines.push(`threads of run ${runId} not ended: ${error instanceof Error ? error.message : String(error)}`);
  }
  return { lines };
};
