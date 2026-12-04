// The contract of the t3 CLI port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/t3cli.test.ts). What cf-watch may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { T3CliPort, T3Question, T3Run, T3Step, ThreadInfo, ThreadStart } from "../../workflows/lib/ports/t3cli.ts";

// What `t3 workflow questions --json` answers, in the test's terms; the real scene renders it as T3 prints it.
export type QuestionsScene = {
  readonly port: T3CliPort;
  asking(questions: ReadonlyArray<T3Question>): void;
  // The CLI exits non-zero and says `output`.
  exiting(output: string): void;
  // The CLI exits 0 and prints `output`, which is not a list of questions.
  answeringNoList(output: string): void;
  // The CLI does not answer within the port's timeout.
  hanging(): void;
  // There is no `t3` to run.
  missing(): void;
};

export type QuestionsSubject = { readonly name: string; readonly open: () => QuestionsScene };

const PR_REVIEW: T3Question = {
  runId: "r1", name: "human-2", title: "Draft PR ready", choices: ["merge", "changes", "close"],
  links: [{ label: "Pull request", url: "https://github.com/acme/app/pull/7" }], commit: "abc1234", detail: "",
};
const SPEC_GATE: T3Question = {
  runId: "r2", name: "spec-gate-1", title: "Spec ready", choices: ["approve", "revise"], links: [], commit: null, detail: "the spec",
};
const STEP_FAILED: T3Question = {
  runId: "r3", name: "implement/failed", title: "implement failed", choices: [], links: [], commit: null, detail: "boom",
};

export const questionsContract = (subject: QuestionsSubject): void => {
  describe(`t3 cli port: ${subject.name}`, () => {
    test("no open question is an empty list, not a failure", async () => {
      const scene = subject.open();
      assert.deepEqual(await scene.port.openQuestions(), { ok: true, questions: [] });
    });

    test("open questions come back typed, in the order T3 lists them", async () => {
      const scene = subject.open();
      scene.asking([SPEC_GATE, PR_REVIEW, STEP_FAILED]);
      assert.deepEqual(await scene.port.openQuestions(), { ok: true, questions: [SPEC_GATE, PR_REVIEW, STEP_FAILED] });
    });

    test("a CLI that exits non-zero is a failure that carries what it said", async () => {
      const scene = subject.open();
      scene.exiting("Error: cannot reach the T3 server");
      const result = await scene.port.openQuestions();
      assert.equal(result.ok, false);
      assert.match(result.ok ? "" : result.reason, /cannot reach the T3 server/);
    });

    test("output that is not a question list is a failure that carries what it said", async () => {
      const scene = subject.open();
      scene.answeringNoList("Error: no server");
      const result = await scene.port.openQuestions();
      assert.equal(result.ok, false);
      assert.match(result.ok ? "" : result.reason, /no server/);
    });

    test("a CLI that does not answer in time is a failure", async () => {
      const scene = subject.open();
      scene.hanging();
      const result = await scene.port.openQuestions();
      assert.equal(result.ok, false);
      assert.match(result.ok ? "" : result.reason, /timed out/);
    });

    test("a missing t3 is a failure, not a thrown error", async () => {
      const scene = subject.open();
      scene.missing();
      assert.equal((await scene.port.openQuestions()).ok, false);
    });
  });
};

// What `t3 workflow list --json` and `t3 workflow show <run> --json` answer, in the test's terms.
export type RunsScene = {
  readonly port: T3CliPort;
  // The server holds these runs (newest first), each with these steps.
  holding(runs: ReadonlyArray<{ readonly run: T3Run; readonly steps: ReadonlyArray<T3Step> }>): void;
  exiting(output: string): void;
  answeringNoList(output: string): void;
  hanging(): void;
  missing(): void;
};

export type RunsSubject = { readonly name: string; readonly open: () => RunsScene };

const WATCH_RUN: T3Run = {
  runId: "7a9e6022e0243b02e3e0fae10fa84f90", workflow: "cf-watch", version: 1, title: "cf-watch live-check/3a3c8f9/cf-watch/",
  status: "completed", detail: null, startedAt: "2026-11-27T07:30:37.167Z", endedAt: "2026-11-27T07:30:39.578Z",
};
const CF_RUN: T3Run = {
  runId: "bde03370fac942d52f57976057326e29", workflow: "cf", version: 6, title: "T-0157 the task",
  status: "waiting", detail: "agent implement", startedAt: "2026-11-27T07:39:49.729Z", endedAt: null,
};
const WATCH_STEPS: ReadonlyArray<T3Step> = [{ name: "watch", kind: "step", status: "completed", attempts: 1, threadId: null }];
const CF_STEPS: ReadonlyArray<T3Step> = [
  { name: "slot", kind: "step", status: "completed", attempts: 1, threadId: null },
  { name: "implement", kind: "agent", status: "running", attempts: 2, threadId: "workflow:abc" },
];

export const runsContract = (subject: RunsSubject): void => {
  describe(`t3 cli port, runs: ${subject.name}`, () => {
    test("a server with no run lists an empty list, not a failure", async () => {
      const scene = subject.open();
      assert.deepEqual(await scene.port.listRuns(), { ok: true, runs: [] });
    });

    test("runs come back typed, in the order T3 lists them (newest first)", async () => {
      const scene = subject.open();
      scene.holding([{ run: CF_RUN, steps: CF_STEPS }, { run: WATCH_RUN, steps: WATCH_STEPS }]);
      assert.deepEqual(await scene.port.listRuns(), { ok: true, runs: [CF_RUN, WATCH_RUN] });
    });

    test("one run is shown with its steps in order", async () => {
      const scene = subject.open();
      scene.holding([{ run: CF_RUN, steps: CF_STEPS }, { run: WATCH_RUN, steps: WATCH_STEPS }]);
      assert.deepEqual(await scene.port.showRun(CF_RUN.runId), { ok: true, run: CF_RUN, steps: CF_STEPS, result: null });
      assert.deepEqual(await scene.port.showRun(WATCH_RUN.runId), { ok: true, run: WATCH_RUN, steps: WATCH_STEPS, result: null });
    });

    test("a run the server does not know is a failure that says so", async () => {
      const scene = subject.open();
      scene.holding([{ run: CF_RUN, steps: CF_STEPS }]);
      const result = await scene.port.showRun("nope");
      assert.equal(result.ok, false);
      assert.match(result.ok ? "" : result.reason, /nope was not found/);
    });

    test("a CLI that exits non-zero is a failure that carries what it said", async () => {
      const scene = subject.open();
      scene.exiting("Error: cannot reach the T3 server");
      for (const result of [await scene.port.listRuns(), await scene.port.showRun("r1"), await scene.port.startRun("w", "k", {}), await scene.port.addProject("/repo"), await scene.port.signalChannel("w", "c"), await scene.port.withdrawQuestion("r1", "human-1", "why")]) {
        assert.equal(result.ok, false);
        assert.match(result.ok ? "" : result.reason, /cannot reach the T3 server/);
      }
    });

    test("output that is not a run list or a run is a failure that carries what it said", async () => {
      const scene = subject.open();
      scene.answeringNoList("Error: no server");
      for (const result of [await scene.port.listRuns(), await scene.port.showRun("r1"), await scene.port.startRun("w", "k", {})]) {
        assert.equal(result.ok, false);
        assert.match(result.ok ? "" : result.reason, /no server/);
      }
    });

    test("a CLI that does not answer in time is a failure", async () => {
      const scene = subject.open();
      scene.hanging();
      for (const result of [await scene.port.listRuns(), await scene.port.withdrawQuestion("r1", "human-1", "why")]) {
        assert.equal(result.ok, false);
        assert.match(result.ok ? "" : result.reason, /timed out/);
      }
    });

    test("a missing t3 is a failure, not a thrown error", async () => {
      const scene = subject.open();
      scene.missing();
      assert.equal((await scene.port.listRuns()).ok, false);
      assert.equal((await scene.port.showRun("r1")).ok, false);
      assert.equal((await scene.port.startRun("w", "k", {})).ok, false);
      assert.equal((await scene.port.addProject("/repo")).ok, false);
      assert.equal((await scene.port.signalChannel("w", "c")).ok, false);
      assert.equal((await scene.port.withdrawQuestion("r1", "human-1", "why")).ok, false);
    });
  });
};

// What `t3 thread start`, `show` and `send` answer, in the test's terms.
export type ThreadsScene = {
  readonly port: T3CliPort;
  // The server holds this thread.
  holdingThread(threadId: string, info: ThreadInfo): void;
  exiting(output: string): void;
  answeringNoList(output: string): void;
  hanging(): void;
  missing(): void;
};

export type ThreadsSubject = { readonly name: string; readonly open: () => ThreadsScene };

const IDLE_THREAD: ThreadInfo = { status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, messages: [] };
const BUSY_THREAD: ThreadInfo = { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "full-access", latestRunId: null, messages: [] };
const WAITING_THREAD: ThreadInfo = { status: "waiting", hasActiveRun: false, pendingRequests: 1, runtimeMode: "approval-required", latestRunId: null, messages: [] };
export const SHIFT_THREAD_START: ThreadStart = {
  project: "/factory/repos/code-factory", title: "cf-watcher: night 2026-11-28", message: "You are the cf watcher.\nSecond line.",
  model: { instanceId: "claudeAgent", model: "claude-opus-5-5" },
};

export const threadsContract = (subject: ThreadsSubject): void => {
  describe(`t3 cli port, threads: ${subject.name}`, () => {
    test("a started thread comes back as its id", async () => {
      const scene = subject.open();
      const started = await scene.port.startThread(SHIFT_THREAD_START);
      assert.equal(started.ok, true);
      assert.notEqual(started.ok ? started.threadId : "", "");
    });

    test("a held thread is shown with its status, whether a turn is active, the open requests and the runtime mode", async () => {
      const scene = subject.open();
      scene.holdingThread("t-idle", IDLE_THREAD);
      scene.holdingThread("t-busy", BUSY_THREAD);
      scene.holdingThread("t-asked", WAITING_THREAD);
      assert.deepEqual(await scene.port.showThread("t-idle"), { ok: true, thread: IDLE_THREAD });
      assert.deepEqual(await scene.port.showThread("t-busy"), { ok: true, thread: BUSY_THREAD });
      assert.deepEqual(await scene.port.showThread("t-asked"), { ok: true, thread: WAITING_THREAD });
    });

    test("a held thread's messages come back oldest first with the turn each belongs to", async () => {
      const scene = subject.open();
      const messages = [{ role: "user", runId: "run-1", text: "[telegram] hi" }, { role: "assistant", runId: "run-1", text: "hello" }];
      scene.holdingThread("t-talked", { ...IDLE_THREAD, latestRunId: "run-1", messages });
      assert.deepEqual(await scene.port.showThread("t-talked", messages.length), { ok: true, thread: { ...IDLE_THREAD, latestRunId: "run-1", messages } });
    });

    test("a thread the server does not know is missing, not unreadable", async () => {
      const scene = subject.open();
      const shown = await scene.port.showThread("nope");
      assert.equal(shown.ok, false);
      assert.equal(!shown.ok && shown.isMissing, true);
      const sent = await scene.port.sendThread("nope", "wake");
      assert.equal(sent.ok, false);
    });

    test("a message is accepted by a held thread", async () => {
      const scene = subject.open();
      scene.holdingThread("t-idle", IDLE_THREAD);
      assert.deepEqual(await scene.port.sendThread("t-idle", "wake: tick at 2026-11-28T10:00:00.000Z"), { ok: true });
    });

    test("a CLI that exits non-zero is a failure that carries what it said, and a thread is not called missing for it", async () => {
      const scene = subject.open();
      scene.exiting("Error: cannot reach the T3 server");
      const started = await scene.port.startThread(SHIFT_THREAD_START);
      const sent = await scene.port.sendThread("t", "m");
      const shown = await scene.port.showThread("t");
      for (const result of [started, sent, shown]) {
        assert.equal(result.ok, false);
        assert.match(result.ok ? "" : result.reason, /cannot reach the T3 server/);
      }
      assert.equal(!shown.ok && shown.isMissing, false);
    });

    test("output that is not a thread is a failure that carries what it said", async () => {
      const scene = subject.open();
      scene.answeringNoList("Error: no server");
      for (const result of [await scene.port.startThread(SHIFT_THREAD_START), await scene.port.showThread("t")]) {
        assert.equal(result.ok, false);
        assert.match(result.ok ? "" : result.reason, /no server/);
      }
    });

    test("a CLI that does not answer in time is a failure and not a missing thread", async () => {
      const scene = subject.open();
      scene.hanging();
      const shown = await scene.port.showThread("t");
      assert.equal(shown.ok, false);
      assert.match(shown.ok ? "" : shown.reason, /timed out/);
      assert.equal(!shown.ok && shown.isMissing, false);
    });

    test("a missing t3 is a failure, not a thrown error", async () => {
      const scene = subject.open();
      scene.missing();
      assert.equal((await scene.port.startThread(SHIFT_THREAD_START)).ok, false);
      assert.equal((await scene.port.showThread("t")).ok, false);
      assert.equal((await scene.port.sendThread("t", "m")).ok, false);
    });
  });
};
