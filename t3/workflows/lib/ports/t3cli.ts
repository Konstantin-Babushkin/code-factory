// The t3 CLI port (cf-ports task 7, L59): the one place the TS side spawns `t3`. Today that is the open questions
// (`t3 workflow questions --json`). The adapter owns the process, the timeout and the shape of the vendor JSON; the
// pipeline sees a typed list or a failure reason, never an exit code, raw output or a vendor object. The real adapter and
// the fake (t3/tests/fakes/t3cli.ts) run one contract suite (t3/tests/contract/t3cli.contract.ts); the recorded
// outputs of the pinned T3 are replayed in t3/tests/t3cli.test.ts.
import { execFile } from "node:child_process";

export type QuestionLink = { readonly label: string; readonly url: string };

export type T3Question = {
  readonly runId: string;
  readonly name: string;
  readonly title: string;
  readonly choices: ReadonlyArray<string>;
  readonly links: ReadonlyArray<QuestionLink>;
  // The commit a PR-review question is about (the question's data), null for any other question.
  readonly commit: string | null;
  // The question's own text (data.text, else data.reason), whole and uncut; "" when it has none.
  readonly detail: string;
};

export type QuestionsResult =
  | { readonly ok: true; readonly questions: ReadonlyArray<T3Question> }
  | { readonly ok: false; readonly reason: string };

export interface T3CliPort {
  openQuestions(): Promise<QuestionsResult>;
}

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const strings = (v: unknown): ReadonlyArray<string> => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

const parseJsonList = (output: string): ReadonlyArray<unknown> | null => {
  const text = output.trim();
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    // a warning line before or after the list
    try {
      value = JSON.parse(text.slice(text.indexOf("["), text.lastIndexOf("]") + 1));
    } catch {
      return null;
    }
  }
  return Array.isArray(value) ? value : null;
};

const toQuestion = (item: unknown): T3Question | null => {
  const q = asRecord(item);
  const runId = str(q.runId);
  const name = str(q.name);
  if (runId === null || name === null) return null;
  const request = asRecord(q.request);
  const data = asRecord(request.data);
  const links = (Array.isArray(request.links) ? request.links : []).map(asRecord)
    .flatMap((l) => (str(l.url) === null ? [] : [{ label: str(l.label) ?? "Link", url: String(l.url) }]));
  return {
    runId, name, title: str(request.title) ?? name, choices: strings(request.choices), links,
    commit: str(data.commit), detail: str(data.text) ?? str(data.reason) ?? "",
  };
};

// null when `output` is not the list `t3 workflow questions --json` prints (bad output = no data); an entry
// without a run id and a name is skipped.
export const parseQuestions = (output: string): ReadonlyArray<T3Question> | null => {
  const list = parseJsonList(output);
  return list === null ? null : list.flatMap((item) => toQuestion(item) ?? []);
};

export type T3CliConfig = {
  // Where `t3` is run from.
  readonly cwd: string;
  // The executable; tests point it at a stub.
  readonly binary?: string;
  readonly timeoutMs?: number;
  // Output beyond this is a failure (the CLI is killed), not a list.
  readonly maxOutputBytes?: number;
  readonly log?: (line: string) => void;
};

const DEFAULT_TIMEOUT_MS = 2 * 60_000;
const DEFAULT_MAX_OUTPUT_BYTES = 64 * 1024 * 1024;
const REASON_CHARS = 200;

const lastChars = (text: string): string => {
  const trimmed = text.trim();
  return trimmed.length > REASON_CHARS ? `…${trimmed.slice(-REASON_CHARS)}` : trimmed;
};

export const createT3Cli = (cfg: T3CliConfig): T3CliPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const timeoutMs = cfg.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const maxOutputBytes = cfg.maxOutputBytes ?? DEFAULT_MAX_OUTPUT_BYTES;
  const failed = (reason: string): QuestionsResult => {
    log(`t3cli: open questions failed: ${reason}`);
    return { ok: false, reason };
  };
  return {
    openQuestions: () =>
      new Promise<QuestionsResult>((resolve) => {
        execFile(cfg.binary ?? "t3", ["workflow", "questions", "--json"], { cwd: cfg.cwd, maxBuffer: maxOutputBytes, timeout: timeoutMs },
          (error, stdout, stderr) => {
            // execFile kills the child for both a timeout and an output over maxBuffer
            if (error?.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER") return resolve(failed(`output over ${maxOutputBytes} bytes`));
            if (error?.killed) return resolve(failed(`timed out after ${Math.round(timeoutMs / 1000)}s`));
            if (error && typeof error.code !== "number") return resolve(failed(`cannot run t3: ${error.message}`));
            if (error) return resolve(failed(`exit ${error.code}: ${lastChars(`${stdout}${stderr}`)}`));
            const questions = parseQuestions(stdout);
            if (questions === null) return resolve(failed(`output is not a question list: ${lastChars(`${stdout}${stderr}`)}`));
            resolve({ ok: true, questions });
          });
      }),
  };
};
