// A fake of the t3 CLI port (cf-ports task 7): the test says what `t3 workflow questions` answers. It models what the
// contract (tests/contract/t3cli.contract.ts) pins and nothing else; the same contract runs on the real adapter, so a
// behaviour this fake has wrong fails there.
import type { QuestionsResult, T3CliPort, T3Question } from "../../workflows/lib/ports/t3cli.ts";
import type { QuestionsScene } from "../contract/t3cli.contract.ts";

export class FakeT3Cli implements T3CliPort, QuestionsScene {
  readonly port: T3CliPort = this;
  calls = 0;
  private answer: QuestionsResult = { ok: true, questions: [] };

  asking(questions: ReadonlyArray<T3Question>): void {
    this.answer = { ok: true, questions };
  }

  exiting(output: string): void {
    this.answer = { ok: false, reason: `exit 1: ${output}` };
  }

  answeringNoList(output: string): void {
    this.answer = { ok: false, reason: `output is not a question list: ${output}` };
  }

  hanging(): void {
    this.answer = { ok: false, reason: "timed out" };
  }

  missing(): void {
    this.answer = { ok: false, reason: "cannot run t3: not found" };
  }

  async openQuestions(): Promise<QuestionsResult> {
    this.calls += 1;
    return this.answer;
  }
}
