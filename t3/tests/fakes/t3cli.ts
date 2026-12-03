// A fake of the t3 CLI port (cf-ports task 7, 10): the test says what `t3 workflow questions`, `list` and `show` answer.
// It models what the contracts (tests/contract/t3cli.contract.ts) pin and nothing else; the same contracts run on the
// real adapter, so a behaviour this fake has wrong fails there.
import type {
  ProjectResult, QuestionsResult, RunResult, RunsResult, SignalResult, T3CliPort, WithdrawResult, T3Question, T3Run, T3Step, ThreadInfo, ThreadSendResult,
  ThreadShowResult, ThreadStart, ThreadStartResult,
} from "../../workflows/lib/ports/t3cli.ts";
import type { QuestionsScene, RunsScene, ThreadsScene } from "../contract/t3cli.contract.ts";

type Held = { readonly run: T3Run; readonly steps: ReadonlyArray<T3Step> };
type Failure = { readonly ok: false; readonly reason: string };

export class FakeT3Cli implements T3CliPort, QuestionsScene, RunsScene, ThreadsScene {
  readonly port: T3CliPort = this;
  calls = 0;
  private answer: QuestionsResult = { ok: true, questions: [] };
  private held: ReadonlyArray<Held> = [];
  readonly started: Array<{ readonly workflow: string; readonly key: string; readonly input: object }> = [];
  readonly projects: string[] = [];
  readonly signalled: Array<{ readonly workflow: string; readonly channel: string }> = [];
  readonly withdrawn: Array<{ readonly runId: string; readonly name: string; readonly reason: string }> = [];
  // Threads of the server, by id; a thread the test never held is one the server does not know.
  private readonly threads = new Map<string, ThreadInfo>();
  readonly startedThreads: ThreadStart[] = [];
  // A thread the fake starts is in its first turn; true: its turn has already ended (a replay then finds it idle).
  isNewThreadIdle = false;
  readonly sentToThreads: Array<{ readonly threadId: string; readonly message: string }> = [];
  // Every call fails like this (the CLI exited, printed junk, hung or is missing).
  private failure: ((noun: string) => Failure) | null = null;

  asking(questions: ReadonlyArray<T3Question>): void {
    this.answer = { ok: true, questions };
  }

  holding(runs: ReadonlyArray<Held>): void {
    this.held = runs;
  }

  holdingThread(threadId: string, info: ThreadInfo): void {
    this.threads.set(threadId, info);
  }

  losingThread(threadId: string): void {
    this.threads.delete(threadId);
  }

  exiting(output: string): void {
    this.answer = { ok: false, reason: `exit 1: ${output}` };
    this.failure = () => ({ ok: false, reason: `exit 1: ${output}` });
  }

  answeringNoList(output: string): void {
    this.answer = { ok: false, reason: `output is not a question list: ${output}` };
    this.failure = (noun) => ({ ok: false, reason: `output is not ${noun}: ${output}` });
  }

  hanging(): void {
    this.answer = { ok: false, reason: "timed out" };
    this.failure = () => ({ ok: false, reason: "timed out" });
  }

  missing(): void {
    this.answer = { ok: false, reason: "cannot run t3: not found" };
    this.failure = () => ({ ok: false, reason: "cannot run t3: not found" });
  }

  async openQuestions(): Promise<QuestionsResult> {
    this.calls += 1;
    return this.answer;
  }

  async listRuns(): Promise<RunsResult> {
    this.calls += 1;
    return this.failure?.("a run list") ?? { ok: true, runs: this.held.map((h) => h.run) };
  }

  async showRun(runId: string): Promise<RunResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a run");
    const found = this.held.find((h) => h.run.runId === runId);
    return found ? { ok: true, run: found.run, steps: found.steps, result: null } : { ok: false, reason: `exit 1: Workflow run ${runId} was not found.` };
  }

  async startRun(workflow: string, key: string, input: object): Promise<RunResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a run");
    this.started.push({ workflow, key, input });
    const run: T3Run = { runId: `started-${key}`, workflow, version: 1, title: `${workflow} ${key}`, status: "running", detail: null, startedAt: "2026-11-27T00:00:00.000Z", endedAt: null };
    return { ok: true, run, steps: [], result: null };
  }

  async addProject(path: string): Promise<ProjectResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a project");
    this.projects.push(path);
    return { ok: true };
  }

  async signalChannel(workflow: string, channel: string): Promise<SignalResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a signal");
    this.signalled.push({ workflow, channel });
    return { ok: true };
  }

  async withdrawQuestion(runId: string, name: string, reason: string): Promise<WithdrawResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a withdrawn question");
    this.withdrawn.push({ runId, name, reason });
    return { ok: true };
  }

  async startThread(request: ThreadStart): Promise<ThreadStartResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a started thread");
    this.startedThreads.push(request);
    const threadId = `thread-${this.startedThreads.length}`;
    this.threads.set(threadId, this.isNewThreadIdle
      ? { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, messages: [] }
      : { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, messages: [] });
    return { ok: true, threadId };
  }

  async showThread(threadId: string, recentMessages = 1): Promise<ThreadShowResult> {
    this.calls += 1;
    if (this.failure !== null) return { ...this.failure("a thread"), isMissing: false };
    const found = this.threads.get(threadId);
    return found ? { ok: true, thread: { ...found, messages: found.messages.slice(-recentMessages) } } : { ok: false, reason: `exit 1: Thread ${threadId} was not found.`, isMissing: true };
  }

  async sendThread(threadId: string, message: string): Promise<ThreadSendResult> {
    this.calls += 1;
    if (this.failure !== null) return this.failure("a sent message");
    if (!this.threads.has(threadId)) return { ok: false, reason: `exit 1: Thread ${threadId} was not found.` };
    this.sentToThreads.push({ threadId, message });
    return { ok: true };
  }
}
