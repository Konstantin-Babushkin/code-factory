// The t3 CLI port (cf-ports task 7, L59): the one place the TS side spawns `t3`. Today that is the open questions
// (`t3 workflow questions --json`) and, read-only, the runs (`t3 workflow list --json`, `t3 workflow show <run> --json`),
// which `make contract.live` uses to see the live engine without writing a workflow file (task 10), and starting a run
// (`t3 workflow start`) adding a project (`t3 project add`) and signalling a channel (`t3 workflow signal`), which only the live scenes do, on a throwaway server selected by `baseDir`.
// Withdrawing a question (L81, cf-pr-sync): `t3 workflow withdraw`. Threads (L64): `t3 thread start`, `show` and `send`, the watcher's shift thread. The adapter owns the process, the timeout and the shape of the vendor JSON; the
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

export type T3Run = {
  readonly runId: string;
  readonly workflow: string;
  readonly version: number;
  readonly title: string;
  readonly status: string;
  readonly detail: string | null;
  readonly startedAt: string;
  readonly endedAt: string | null;
};

// `threadId`: the thread of an agent step once it has one, null for any other step.
export type T3Step = { readonly name: string; readonly kind: string; readonly status: string; readonly attempts: number; readonly threadId: string | null };

export type RunsResult =
  | { readonly ok: true; readonly runs: ReadonlyArray<T3Run> }
  | { readonly ok: false; readonly reason: string };

export type RunResult =
  // `result` is what the workflow body returned (null while the run has none); its shape is the workflow's own.
  | { readonly ok: true; readonly run: T3Run; readonly steps: ReadonlyArray<T3Step>; readonly result: unknown }
  | { readonly ok: false; readonly reason: string };

export type ProjectResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export type SignalResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export type WithdrawResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export type ThreadModel = { readonly instanceId: string; readonly model: string };
export type ThreadStart = { readonly project: string; readonly title: string; readonly message: string; readonly model: ThreadModel };
export type ThreadStartResult =
  | { readonly ok: true; readonly threadId: string }
  | { readonly ok: false; readonly reason: string };

// What `t3 thread show` says about a thread, as far as the watcher reads it (T3 0.1.12: `completed`, `failed` and
// `interrupted` threads take a message; `running` and `waiting` (a background task still pending) are in a turn).
export type ThreadInfo = {
  readonly status: string;
  readonly hasActiveRun: boolean;
  readonly pendingRequests: number;
  readonly runtimeMode: string;
  // The id of the thread's latest turn (it changes when a new turn starts), null when it has none.
  readonly latestRunId: string | null;
  // The thread's latest messages, oldest first, as many as `showThread` was asked for (cf-tg finds the turn of its message in them).
  readonly messages: ReadonlyArray<ThreadMessage>;
};
// `runId` is the turn the message belongs to: a user message and the assistant's reply to it share one (T3 0.1.12), null when T3 gives none.
export type ThreadMessage = { readonly role: string; readonly runId: string | null; readonly text: string };
export type ThreadShowResult =
  | { readonly ok: true; readonly thread: ThreadInfo }
  // isMissing: the server says the thread does not exist (any other failure leaves it unknown).
  | { readonly ok: false; readonly reason: string; readonly isMissing: boolean };
export type ThreadSendResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export interface T3CliPort {
  openQuestions(): Promise<QuestionsResult>;
  // Every run, newest first.
  listRuns(): Promise<RunsResult>;
  showRun(runId: string): Promise<RunResult>;
  // Starts `workflow` under `key` (the same key is the same run) with `input` as its payload; the run as it stands then.
  startRun(workflow: string, key: string, input: object): Promise<RunResult>;
  // Registers the checkout at `path` as a project of the server: `T3.pullRequests` answers nothing (its wait times out) for a project the server does not know.
  addProject(path: string): Promise<ProjectResult>;
  // Wakes the waits of `workflow` on `channel` with a null value (a wait of the engine port takes none), as `signalAll` of a run does: ok is the CLI accepting it, not a wait having woken.
  signalChannel(workflow: string, channel: string): Promise<SignalResult>;
  // Ends the open question `name` of run `runId` unanswered (`t3 workflow withdraw`): the run goes on as if the question timed out. `reason` is kept on the question's step.
  withdrawQuestion(runId: string, name: string, reason: string): Promise<WithdrawResult>;
  // A new thread in the project folder (no worktree), its first turn is `message`; the thread's runtime mode is the server's (full-access on the factory).
  startThread(request: ThreadStart): Promise<ThreadStartResult>;
  // `recentMessages`: how many of the latest messages come back in `messages`.
  showThread(threadId: string, recentMessages?: number): Promise<ThreadShowResult>;
  // Does not wait for the turn: a busy thread takes the message as its next turn.
  sendThread(threadId: string, message: string): Promise<ThreadSendResult>;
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

const num = (v: unknown, otherwise: number): number => (typeof v === "number" && Number.isFinite(v) ? v : otherwise);

const toRun = (item: unknown): T3Run | null => {
  const r = asRecord(item);
  const runId = str(r.runId);
  const workflow = str(r.workflow);
  const status = str(r.status);
  if (runId === null || workflow === null || status === null) return null;
  return {
    runId, workflow, version: num(r.version, 0), title: str(r.title) ?? "", status, detail: str(r.detail),
    startedAt: str(r.startedAt) ?? "", endedAt: str(r.endedAt),
  };
};

// null when `output` is not the list `t3 workflow list --json` prints; an entry without a run id, a workflow and a
// status is skipped.
export const parseRuns = (output: string): ReadonlyArray<T3Run> | null => {
  const list = parseJsonList(output);
  return list === null ? null : list.flatMap((item) => toRun(item) ?? []);
};

// null when `output` is not what `t3 workflow show <run> --json` prints (an object with a run).
export const parseRunShow = (output: string): { readonly run: T3Run; readonly steps: ReadonlyArray<T3Step>; readonly result: unknown } | null => {
  let value: unknown;
  try {
    value = JSON.parse(output.trim());
  } catch {
    return null;
  }
  const shown = asRecord(value);
  const run = toRun(shown.run);
  if (run === null) return null;
  const steps = (Array.isArray(shown.steps) ? shown.steps : []).map(asRecord).flatMap((s) => {
    const name = str(s.name);
    return name === null ? [] : [{ name, kind: str(s.kind) ?? "", status: str(s.status) ?? "", attempts: num(s.attempts, 1), threadId: str(s.threadId) }];
  });
  return { run, steps, result: asRecord(shown.run).result ?? null };
};

// null when `output` is not what `t3 thread start --json` prints (an object with a thread id).
export const parseThreadStart = (output: string): string | null => {
  try {
    return str(asRecord(JSON.parse(output.trim())).threadId);
  } catch {
    return null;
  }
};

// null when `output` is not what `t3 thread show --json` prints (an object with a thread that has a status).
export const parseThreadShow = (output: string): ThreadInfo | null => {
  let value: unknown;
  try {
    value = JSON.parse(output.trim());
  } catch {
    return null;
  }
  const thread = asRecord(asRecord(value).thread);
  const status = str(thread.status);
  if (status === null) return null;
  const listed = asRecord(value).messages;
  const messages = (Array.isArray(listed) ? listed : []).map(asRecord).map((m) => ({ role: str(m.role) ?? "", runId: str(m.runId), text: str(m.text) ?? "" }));
  return {
    status, hasActiveRun: str(thread.activeRunId) !== null, pendingRequests: num(thread.pendingRequestCount, 0), runtimeMode: str(thread.runtimeMode) ?? "",
    latestRunId: str(thread.latestRunId), messages,
  };
};

// How T3 0.1.12 words a thread id it does not know, for `show` and for `send`.
const isMissingThread = (reason: string): boolean => /was not found|is no longer available/.test(reason);

export type T3CliConfig = {
  // Where `t3` is run from.
  readonly cwd: string;
  // The executable; tests point it at a stub.
  readonly binary?: string;
  // The T3 data directory of the server to ask (`--base-dir`); absent: the server of this user's T3 home.
  readonly baseDir?: string;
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

type Ran = { readonly ok: true; readonly stdout: string; readonly stderr: string } | { readonly ok: false; readonly reason: string };

export const createT3Cli = (cfg: T3CliConfig): T3CliPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const timeoutMs = cfg.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const maxOutputBytes = cfg.maxOutputBytes ?? DEFAULT_MAX_OUTPUT_BYTES;
  const spawnT3 = (args: ReadonlyArray<string>): Promise<Ran> =>
    new Promise<Ran>((resolve) => {
      execFile(cfg.binary ?? "t3", [...args, ...(cfg.baseDir === undefined ? [] : ["--base-dir", cfg.baseDir])], { cwd: cfg.cwd, maxBuffer: maxOutputBytes, timeout: timeoutMs }, (error, stdout, stderr) => {
        // execFile kills the child for both a timeout and an output over maxBuffer
        if (error?.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER") return resolve({ ok: false, reason: `output over ${maxOutputBytes} bytes` });
        if (error?.killed) return resolve({ ok: false, reason: `timed out after ${Math.round(timeoutMs / 1000)}s` });
        if (error && typeof error.code !== "number") return resolve({ ok: false, reason: `cannot run t3: ${error.message}` });
        if (error) return resolve({ ok: false, reason: `exit ${error.code}: ${lastChars(`${stdout}${stderr}`)}` });
        resolve({ ok: true, stdout, stderr });
      });
    });
  // One failure path for every call: the reason is logged once, with what was asked.
  const ask = async <T>(what: string, args: ReadonlyArray<string>, parse: (stdout: string) => T | null, notData: string): Promise<{ ok: true; value: T } | { ok: false; reason: string }> => {
    const ran = await spawnT3(args);
    const fail = (reason: string) => {
      log(`t3cli: ${what} failed: ${reason}`);
      return { ok: false, reason } as const;
    };
    if (!ran.ok) return fail(ran.reason);
    const value = parse(ran.stdout);
    return value === null ? fail(`${notData}: ${lastChars(`${ran.stdout}${ran.stderr}`)}`) : { ok: true, value };
  };
  return {
    openQuestions: async () => {
      const asked = await ask("open questions", ["workflow", "questions", "--json"], parseQuestions, "output is not a question list");
      return asked.ok ? { ok: true, questions: asked.value } : asked;
    },
    listRuns: async () => {
      const asked = await ask("list runs", ["workflow", "list", "--json"], parseRuns, "output is not a run list");
      return asked.ok ? { ok: true, runs: asked.value } : asked;
    },
    showRun: async (runId) => {
      const asked = await ask(`show run ${runId}`, ["workflow", "show", runId, "--json"], parseRunShow, "output is not a run");
      return asked.ok ? { ok: true, ...asked.value } : asked;
    },
    startRun: async (workflow, key, input) => {
      const asked = await ask(`start ${workflow} ${key}`, ["workflow", "start", workflow, "--key", key, "--input", JSON.stringify(input), "--json"], parseRunShow, "output is not a run");
      return asked.ok ? { ok: true, ...asked.value } : asked;
    },
    addProject: async (path) => {
      const asked = await ask(`add project ${path}`, ["project", "add", path], () => true, "unreachable");
      return asked.ok ? { ok: true } : asked;
    },
    signalChannel: async (workflow, channel) => {
      const asked = await ask(`signal ${workflow} ${channel}`, ["workflow", "signal", "null", "--workflow", workflow, "--channel", channel], () => true, "unreachable");
      return asked.ok ? { ok: true } : asked;
    },
    withdrawQuestion: async (runId, name, reason) => {
      const asked = await ask(`withdraw ${runId} ${name}`, ["workflow", "withdraw", "--run", runId, "--wait", name, "--reason", reason, "--json"], () => true, "unreachable");
      return asked.ok ? { ok: true } : asked;
    },
    startThread: async (request) => {
      const args = ["thread", "start", "--provider", request.model.instanceId, "--model", request.model.model, "--title", request.title, "--json", request.project, request.message];
      const asked = await ask(`start thread ${request.title}`, args, parseThreadStart, "output is not a started thread");
      return asked.ok ? { ok: true, threadId: asked.value } : asked;
    },
    showThread: async (threadId, recentMessages = 1) => {
      const asked = await ask(`show thread ${threadId}`, ["thread", "show", threadId, "--json", "--messages", String(recentMessages)], parseThreadShow, "output is not a thread");
      return asked.ok ? { ok: true, thread: asked.value } : { ok: false, reason: asked.reason, isMissing: isMissingThread(asked.reason) };
    },
    sendThread: async (threadId, message) => {
      const asked = await ask(`send to thread ${threadId}`, ["thread", "send", threadId, "--json", message], () => true, "unreachable");
      return asked.ok ? { ok: true } : asked;
    },
  };
};
