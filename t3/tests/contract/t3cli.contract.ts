// The contract of the t3 CLI port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/t3cli.test.ts). What cf-watch may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { T3CliPort, T3Question } from "../../workflows/lib/ports/t3cli.ts";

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
