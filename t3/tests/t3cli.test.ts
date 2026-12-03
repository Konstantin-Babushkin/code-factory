// The t3 CLI port on the fake and on the real adapter (a stub `t3` script), the parser's cases, and the recorded T3 outputs.
import assert from "node:assert/strict";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import { createT3Cli, parseQuestions, parseRunShow, parseRuns, parseThreadShow, parseThreadStart, type T3Question, type ThreadInfo } from "../workflows/lib/ports/t3cli.ts";
import { questionsContract, runsContract, threadsContract, SHIFT_THREAD_START, type QuestionsScene, type RunsScene, type ThreadsScene } from "./contract/t3cli.contract.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

const FIXTURES = new URL("./fixtures/t3/0.1.12/", import.meta.url);
const fixture = (name: string): string => readFileSync(new URL(name, FIXTURES), "utf8");

questionsContract({ name: "fake", open: () => new FakeT3Cli() });
runsContract({ name: "fake", open: () => new FakeT3Cli() });

const tmp = makeTempDir("cf-t3cli-");
after(removeTempDirs);

type StubScene = QuestionsScene & { printing(stdout: string, exitCode?: number, stderr?: string): void; limitOutput(bytes: number): void; readonly lines: string[] };

// What `t3 workflow questions --json` prints for `q`: the entry shape recorded in fixtures/t3/0.1.12/workflow-questions-open.json.
const vendorEntry = (q: T3Question): unknown => ({
  runId: q.runId, name: q.name, kind: "review", askedAt: "2026-11-27T07:10:00.000Z", thread: "t",
  request: {
    title: q.title, choices: q.choices, choiceDetails: [], links: q.links, kind: "review",
    data: { ...(q.commit === null ? {} : { commit: q.commit }), ...(q.detail === "" ? {} : { text: q.detail }) },
  },
});

const openReal = (): StubScene => {
  const dir = mkdtempSync(join(tmp, "t3-"));
  const binary = join(dir, "t3");
  const lines: string[] = [];
  let timeoutMs = 10_000;
  let maxOutputBytes: number | undefined;
  const script = (body: string): void => {
    writeFileSync(binary, `#!/bin/sh\n${body}\n`);
    chmodSync(binary, 0o755);
  };
  const printing = (stdout: string, exitCode = 0, stderr = ""): void => {
    writeFileSync(join(dir, "out"), stdout);
    writeFileSync(join(dir, "err"), stderr);
    script(`[ "$*" = "workflow questions --json" ] || { echo "unexpected args: $*" >&2; exit 64; }\ncat '${join(dir, "out")}'\ncat '${join(dir, "err")}' >&2\nexit ${exitCode}`);
  };
  printing("[]");
  return {
    lines,
    get port() {
      return createT3Cli({ cwd: dir, binary, timeoutMs, maxOutputBytes, log: (line) => lines.push(line) });
    },
    printing,
    limitOutput: (bytes) => { maxOutputBytes = bytes; },
    asking: (questions) => printing(JSON.stringify(questions.map(vendorEntry))),
    exiting: (output) => printing(output, 1),
    answeringNoList: (output) => printing(output),
    hanging: () => {
      timeoutMs = 300;
      script("exec sleep 5");
    },
    missing: () => rmSync(binary),
  };
};
questionsContract({ name: "real, on a stub t3", open: openReal });

// A stub `t3` that answers `workflow list --json` and `workflow show <run> --json` the way T3 0.1.12 prints them
// (fixtures/t3/0.1.12/workflow-list.json, workflow-show.json: more fields than the port reads).
const openRealRuns = (): RunsScene => {
  const dir = mkdtempSync(join(tmp, "t3-runs-"));
  const binary = join(dir, "t3");
  let timeoutMs = 10_000;
  const script = (body: string): void => {
    writeFileSync(binary, `#!/bin/sh\n${body}\n`);
    chmodSync(binary, 0o755);
  };
  const printing = (stdout: string, exitCode = 0, stderr = ""): void => {
    writeFileSync(join(dir, "out"), stdout);
    writeFileSync(join(dir, "err"), stderr);
    script(`cat '${join(dir, "out")}'\ncat '${join(dir, "err")}' >&2\nexit ${exitCode}`);
  };
  const vendor = (r: unknown) => ({ ...(r as object), result: null, pauses: 0, retired: false, resumesAt: null, parentRunId: null, parentStep: null });
  printing("[]");
  return {
    get port() {
      return createT3Cli({ cwd: dir, binary, timeoutMs, log: () => {} });
    },
    holding: (held) => {
      const showCase = held.map((h) => {
        writeFileSync(join(dir, `show-${h.run.runId}`), JSON.stringify({ run: vendor(h.run), steps: h.steps.map((st) => ({ detail: null, result: null, ...st })) }));
        return `  "workflow show ${h.run.runId} --json") cat '${join(dir, `show-${h.run.runId}`)}' ;;`;
      }).join("\n");
      writeFileSync(join(dir, "list"), JSON.stringify(held.map((h) => vendor(h.run))));
      script(`case "$*" in\n  "workflow list --json") cat '${join(dir, "list")}' ;;\n${showCase}\n  workflow\\ show\\ *) echo "Workflow run $3 was not found." >&2; exit 1 ;;\n  *) echo "unexpected args: $*" >&2; exit 64 ;;\nesac`);
    },
    exiting: (output) => printing(output, 1),
    answeringNoList: (output) => printing(output),
    hanging: () => {
      timeoutMs = 300;
      script("exec sleep 5");
    },
    missing: () => rmSync(binary),
  };
};
runsContract({ name: "real, on a stub t3", open: openRealRuns });

threadsContract({ name: "fake", open: () => new FakeT3Cli() });

// A stub `t3` that answers `thread start`, `thread show <id>` and `thread send <id>` the way T3 0.1.12 prints them.
const openRealThreads = (): ThreadsScene => {
  const dir = mkdtempSync(join(tmp, "t3-threads-"));
  const binary = join(dir, "t3");
  let timeoutMs = 10_000;
  const script = (body: string): void => {
    writeFileSync(binary, `#!/bin/sh\n${body}\n`);
    chmodSync(binary, 0o755);
  };
  const files = (name: string): string => `'${join(dir, name)}'`;
  const base = (): void => {
    writeFileSync(join(dir, "started"), '{"threadId":"t-started","projectId":"p","runId":"r"}');
    script([
      'case "$1 $2" in',
      `  "thread start") cat ${files("started")} ;;`,
      `  "thread show") if [ -f "${dir}/show-$3" ]; then cat "${dir}/show-$3"; else echo "Thread $3 was not found." >&2; exit 1; fi ;;`,
      `  "thread send") if [ -f "${dir}/show-$3" ]; then echo '{"status":"starting"}'; else echo "Thread $3 was not found." >&2; exit 1; fi ;;`,
      '  *) echo "unexpected args: $*" >&2; exit 64 ;;',
      "esac",
    ].join("\n"));
  };
  base();
  const printing = (stdout: string, exitCode = 0): void => {
    writeFileSync(join(dir, "out"), stdout);
    script(`cat ${files("out")}\nexit ${exitCode}`);
  };
  return {
    get port() {
      return createT3Cli({ cwd: dir, binary, timeoutMs, log: () => {} });
    },
    holdingThread: (threadId: string, info: ThreadInfo) => {
      writeFileSync(join(dir, `show-${threadId}`), JSON.stringify({
        thread: { threadId, status: info.status, activeRunId: info.hasActiveRun ? "run:1" : null, pendingRequestCount: info.pendingRequests, runtimeMode: info.runtimeMode, latestRunId: info.latestRunId, title: "t" },
        messages: info.messages, error: null,
      }));
    },
    exiting: (output) => printing(output, 1),
    answeringNoList: (output) => printing(output),
    hanging: () => {
      timeoutMs = 300;
      script("exec sleep 5");
    },
    missing: () => rmSync(binary),
  };
};
threadsContract({ name: "real, on a stub t3", open: openRealThreads });

describe("t3 cli port, threads, real adapter only", () => {
  const recorder = (baseDir?: string) => {
    const dir = mkdtempSync(join(tmp, "t3-thread-args-"));
    const binary = join(dir, "t3");
    writeFileSync(join(dir, "reply"), fixture("thread-start.json"));
    writeFileSync(binary, `#!/bin/sh\nprintf '%s\\n' "$@" > '${join(dir, "args")}'\ncat '${join(dir, "reply")}'\n`);
    chmodSync(binary, 0o755);
    return { port: createT3Cli({ cwd: dir, binary, baseDir, log: () => {} }), args: () => readFileSync(join(dir, "args"), "utf8").trim().split("\n") };
  };

  test("it asks `t3 thread start` with the provider, model and title as flags and the project and the whole message as arguments", async () => {
    const t3 = recorder("/tmp/some-base");
    const started = await t3.port.startThread(SHIFT_THREAD_START);
    assert.deepEqual(started, { ok: true, threadId: "mcp:6f7178f4-79a2-49eb-9eb3-6a104d89ef3e" });
    assert.deepEqual(t3.args(), [
      "thread", "start", "--provider", "claudeAgent", "--model", "claude-opus-5-5", "--title", "cf-watcher: night 2026-11-28", "--json",
      "/factory/repos/code-factory", "You are the cf watcher.", "Second line.", "--base-dir", "/tmp/some-base",
    ]);
  });

  test("it asks `t3 thread show <id> --json --messages <count>`, one message unless asked for more, and `t3 thread send <id> --json <message>`", async () => {
    const t3 = recorder();
    await t3.port.showThread("t-1");
    assert.deepEqual(t3.args(), ["thread", "show", "t-1", "--json", "--messages", "1"]);
    await t3.port.showThread("t-1", 100);
    assert.deepEqual(t3.args(), ["thread", "show", "t-1", "--json", "--messages", "100"]);
    await t3.port.sendThread("t-1", "wake: tick at 2026-11-28T10:00:00.000Z");
    assert.deepEqual(t3.args(), ["thread", "send", "t-1", "--json", "wake: tick at 2026-11-28T10:00:00.000Z"]);
  });

  test("the real `thread show` of a finished thread is idle and full-access", () => {
    assert.deepEqual(parseThreadShow(fixture("thread-show.json")), {
      status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "full-access",
      latestRunId: "run:thread:mcp%3A6f7178f4-79a2-49eb-9eb3-6a104d89ef3e:ordinal:5",
      messages: [{ role: "assistant", runId: "run:thread:mcp%3A6f7178f4-79a2-49eb-9eb3-6a104d89ef3e:ordinal:5", text: "Task bxhnpvcw1 finished with exit code 0. Nothing else to do." }],
    });
  });

  test("the real `thread show` of a thread with two turns gives each user message and its reply the same run id, oldest first", () => {
    const thread = parseThreadShow(fixture("thread-show-turns.json"));
    const run = (n: number): string => `run:thread:mcp%3Af188fada-0693-41c7-b21e-00d7a0d27cf9:ordinal:${n}`;
    assert.equal(thread?.latestRunId, run(4));
    assert.deepEqual(thread?.messages.map((m) => [m.role, m.runId, m.text.slice(0, 12)]), [
      ["user", run(1), "Reply with t"], ["assistant", run(1), "ok"], ["user", run(2), "[telegram] r"], ["assistant", run(2), "pong"],
      ["user", run(3), "Run the shel"], ["assistant", run(3), "Blocked: the"], ["user", run(4), "[telegram] r"], ["assistant", run(4), "queued"],
    ]);
  });

  test("the real `thread send --json` prints the thread, the message and the run it started", () => {
    const sent = JSON.parse(fixture("thread-send.json")) as Record<string, unknown>;
    assert.equal(sent.runId, "run:thread:mcp%3Af188fada-0693-41c7-b21e-00d7a0d27cf9:ordinal:2");
    assert.equal(sent.delivery, "started");
  });

  test("the messages keep their role, run and text, and an empty or missing text or run is kept as empty or null", () => {
    const shown = (messages: string): unknown => parseThreadShow(`{"thread":{"status":"completed","latestRunId":"r2"},"messages":${messages}}`);
    const info = (messages: ReadonlyArray<{ role: string; runId: string | null; text: string }>) =>
      ({ status: "completed", hasActiveRun: false, pendingRequests: 0, runtimeMode: "", latestRunId: "r2", messages });
    assert.deepEqual(shown("[]"), info([]));
    assert.deepEqual(shown('[{"role":"user","text":"hi"}]'), info([{ role: "user", runId: null, text: "hi" }]));
    assert.deepEqual(shown('[{"role":"assistant","runId":"r2"}]'), info([{ role: "assistant", runId: "r2", text: "" }]));
    assert.deepEqual(shown('[{"role":"user","runId":"r2","text":"a"},{"role":"assistant","runId":"r2","text":"done"}]'), info([{ role: "user", runId: "r2", text: "a" }, { role: "assistant", runId: "r2", text: "done" }]));
  });

  test("the real `thread start` prints the thread id", () => {
    assert.equal(parseThreadStart(fixture("thread-start.json")), "mcp:6f7178f4-79a2-49eb-9eb3-6a104d89ef3e");
  });

  test("the real `show` of an unknown thread exits 1 and says it is no longer available, which the adapter calls missing", async () => {
    assert.equal(fixture("thread-show-missing.exit").trim(), "1");
    assert.equal(parseThreadShow(fixture("thread-show-missing.stdout")), null);
    const dir = mkdtempSync(join(tmp, "t3-thread-missing-"));
    const binary = join(dir, "t3");
    writeFileSync(join(dir, "err"), fixture("thread-show-missing.stderr"));
    writeFileSync(binary, `#!/bin/sh\ncat '${join(dir, "err")}' >&2\nexit 1\n`);
    chmodSync(binary, 0o755);
    const shown = await createT3Cli({ cwd: dir, binary, log: () => {} }).showThread("no-such-thread");
    assert.equal(!shown.ok && shown.isMissing, true);
  });

  test("a thread without a status, a start without a thread id and anything that is not JSON are no data; a missing count is no open request", () => {
    for (const output of ["", "Error: down", "{}", '{"thread":{}}', '{"thread":{"status":""}}', "[]", "null"]) assert.equal(parseThreadShow(output), null, output);
    for (const output of ["", "Error: down", "{}", '{"threadId":""}', '{"threadId":3}', "[]", "null"]) assert.equal(parseThreadStart(output), null, output);
    assert.deepEqual(parseThreadShow('{"thread":{"status":"running","activeRunId":"r"}}'), { status: "running", hasActiveRun: true, pendingRequests: 0, runtimeMode: "", latestRunId: null, messages: [] });
  });
});

describe("t3 cli port, real adapter only", () => {
  test("it asks `t3 workflow questions --json`, nothing else", async () => {
    const scene = openReal();
    scene.printing("[]");
    assert.deepEqual(await scene.port.openQuestions(), { ok: true, questions: [] });
  });

  test("a failure is logged with the reason", async () => {
    const scene = openReal();
    scene.exiting("Error: down");
    await scene.port.openQuestions();
    assert.deepEqual(scene.lines, ["t3cli: open questions failed: exit 1: Error: down"]);
  });

  test("a failure reason keeps the end of a long output", async () => {
    const scene = openReal();
    scene.exiting(`${"x".repeat(500)}the end`);
    const result = await scene.port.openQuestions();
    assert.equal(result.ok, false);
    const reason = result.ok ? "" : result.reason;
    assert.ok(reason.endsWith("the end") && reason.length < 260, reason);
  });

  test("a warning on stderr does not spoil a list on stdout", async () => {
    const scene = openReal();
    scene.printing("[]", 0, "warning: [update available]");
    assert.deepEqual(await scene.port.openQuestions(), { ok: true, questions: [] });
  });

  test("what a failing CLI says on stderr is in the reason", async () => {
    const scene = openReal();
    scene.printing("", 3, "Error: bad token");
    assert.deepEqual(await scene.port.openQuestions(), { ok: false, reason: "exit 3: Error: bad token" });
  });

  test("an output over the limit is reported as that, not as a timeout", async () => {
    const scene = openReal();
    scene.limitOutput(100);
    scene.printing(`[${" ".repeat(500)}]`);
    assert.deepEqual(await scene.port.openQuestions(), { ok: false, reason: "output over 100 bytes" });
  });

  test("a missing t3 says so", async () => {
    const scene = openReal();
    scene.missing();
    const result = await scene.port.openQuestions();
    assert.match(result.ok ? "" : result.reason, /^cannot run t3: /);
  });
});

describe("t3 cli port: starting a run on the server of a base dir", () => {
  const showFixture = fixture("workflow-show.json");
  const stub = (baseDir?: string) => {
    const dir = mkdtempSync(join(tmp, "t3-start-"));
    const binary = join(dir, "t3");
    writeFileSync(join(dir, "show"), showFixture);
    writeFileSync(binary, `#!/bin/sh\nprintf '%s\\n' "$@" > '${join(dir, "args")}'\ncat '${join(dir, "show")}'\n`);
    chmodSync(binary, 0o755);
    return { port: createT3Cli({ cwd: dir, binary, baseDir, log: () => {} }), args: () => readFileSync(join(dir, "args"), "utf8").trim().split("\n") };
  };

  test("it asks `t3 workflow start <workflow> --key <key> --input <json> --json` and returns the run with its result", async () => {
    const t3 = stub();
    const result = await t3.port.startRun("cf-engine-probe", "k1", { channel: "c" });
    assert.deepEqual(t3.args(), ["workflow", "start", "cf-engine-probe", "--key", "k1", "--input", '{"channel":"c"}', "--json"]);
    assert.equal(result.ok && result.run.workflow, "cf-watch");
    assert.deepEqual(result.ok && result.result, ["sent: [IMG] origin/main 3a3c8f9"]);
  });

  test("it asks `t3 project add <path>` on the server of the base dir and says whether the CLI accepted it", async () => {
    const t3 = stub("/tmp/some-base");
    assert.deepEqual(await t3.port.addProject("/factory/repos/smoke"), { ok: true });
    assert.deepEqual(t3.args(), ["project", "add", "/factory/repos/smoke", "--base-dir", "/tmp/some-base"]);
  });

  test("it asks `t3 workflow signal null --workflow <workflow> --channel <channel>` on the server of the base dir", async () => {
    const t3 = stub("/tmp/some-base");
    assert.deepEqual(await t3.port.signalChannel("cf-engine-probe", "c1"), { ok: true });
    assert.deepEqual(t3.args(), ["workflow", "signal", "null", "--workflow", "cf-engine-probe", "--channel", "c1", "--base-dir", "/tmp/some-base"]);
  });

  test("it asks `t3 workflow withdraw --run <run> --wait <name> --reason <reason> --json` and says whether the CLI accepted it", async () => {
    const t3 = stub("/tmp/some-base");
    assert.deepEqual(await t3.port.withdrawQuestion("run-7", "human-2", "PR merged on GitHub"), { ok: true });
    assert.deepEqual(t3.args(), ["workflow", "withdraw", "--run", "run-7", "--wait", "human-2", "--reason", "PR merged on GitHub", "--json", "--base-dir", "/tmp/some-base"]);
  });

  test("a base dir is passed to every command as --base-dir, and without one nothing is added", async () => {
    const withDir = stub("/tmp/some-base");
    await withDir.port.listRuns();
    assert.deepEqual(withDir.args().slice(-2), ["--base-dir", "/tmp/some-base"]);
    await withDir.port.showRun("r1");
    assert.deepEqual(withDir.args(), ["workflow", "show", "r1", "--json", "--base-dir", "/tmp/some-base"]);
    const without = stub();
    await without.port.listRuns();
    assert.deepEqual(without.args(), ["workflow", "list", "--json"]);
  });
});

const entry = (over: Record<string, unknown> = {}, request: Record<string, unknown> = {}) => ({
  runId: "r1", name: "human-1", request: { title: "Draft PR ready", choices: ["merge"], links: [], data: {}, ...request }, ...over,
});

describe("parseQuestions", () => {
  test("an entry becomes a question with its title, choices, links, commit and text", () => {
    const [q] = parseQuestions(JSON.stringify([entry({}, {
      links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], data: { text: "the text", commit: "abc" },
    })]))!;
    assert.deepEqual(q, {
      runId: "r1", name: "human-1", title: "Draft PR ready", choices: ["merge"],
      links: [{ label: "Pull request", url: "https://github.com/o/r/pull/7" }], commit: "abc", detail: "the text",
    });
  });

  test("the text is whole, and the reason stands in for a missing text", () => {
    const long = "x".repeat(2000);
    assert.equal(parseQuestions(JSON.stringify([entry({}, { data: { text: long } })]))![0]!.detail, long);
    assert.equal(parseQuestions(JSON.stringify([entry({}, { data: { reason: "boom" } })]))![0]!.detail, "boom");
    assert.equal(parseQuestions(JSON.stringify([entry({}, { data: { text: "t", reason: "r" } })]))![0]!.detail, "t");
    assert.equal(parseQuestions(JSON.stringify([entry({}, { data: { summary: "handoff" } })]))![0]!.detail, "");
  });

  test("a missing title is the step name, a missing link label is `Link`, a link without a url is dropped", () => {
    const [q] = parseQuestions(JSON.stringify([entry({}, { title: undefined, links: [{ url: "https://x.test/a" }, { label: "no url" }, "junk"] })]))!;
    assert.equal(q!.title, "human-1");
    assert.deepEqual(q!.links, [{ label: "Link", url: "https://x.test/a" }]);
  });

  test("an empty commit is no commit; choices that are not strings are dropped", () => {
    const [q] = parseQuestions(JSON.stringify([entry({}, { choices: ["a", 3, null, "b"], data: { commit: "" } })]))!;
    assert.equal(q!.commit, null);
    assert.deepEqual(q!.choices, ["a", "b"]);
  });

  test("an entry without a run id or a name is skipped, the others stay", () => {
    const got = parseQuestions(JSON.stringify([{ runId: "r2" }, entry(), { name: "x" }, "junk", null, entry({ runId: "" })]));
    assert.deepEqual(got!.map((q) => q.runId), ["r1"]);
  });

  test("an entry without a request still has a title and no choices", () => {
    const [q] = parseQuestions(JSON.stringify([{ runId: "r1", name: "human-1" }]))!;
    assert.deepEqual(q, { runId: "r1", name: "human-1", title: "human-1", choices: [], links: [], commit: null, detail: "" });
  });

  test("a list with a line of noise around it is still read", () => {
    assert.equal(parseQuestions(`warning\n${JSON.stringify([entry()])}\n`)?.length, 1);
    assert.equal(parseQuestions(`${JSON.stringify([entry()])}\ndone`)?.length, 1);
  });

  test("anything that is not a list is no data", () => {
    assert.deepEqual(parseQuestions("[]"), []);
    assert.deepEqual(parseQuestions(" [] \n"), []);
    for (const output of ["Error: no server", "{}", "", "null", "\"[]\"", "[}"]) assert.equal(parseQuestions(output), null, output);
  });
});

describe("recorded outputs of the pinned T3", () => {
  test("the real `questions --json` with nothing open is an empty list", () => {
    assert.deepEqual(parseQuestions(fixture("workflow-questions.json")), []);
  });

  test("a question list of the recorded shape comes back typed", () => {
    assert.deepEqual(parseQuestions(fixture("workflow-questions-open.json")), [
      {
        runId: "4f1c0e9a2b7d4c58a3e1f6d09b2c7a11", name: "human-2", title: "Draft PR ready", choices: ["merge", "changes", "close"],
        links: [{ label: "Pull request", url: "https://github.com/acme/app/pull/7" }], commit: "abc1234def5678", detail: "",
      },
      {
        runId: "9b2e7a6c1d3f4e80b5a4c7d2e1f09a33", name: "spec-gate-1", title: "Spec ready", choices: ["approve", "revise"],
        links: [], commit: null, detail: "Goal: ...",
      },
    ]);
  });

  test("the real `list --json` is a run list: newest first, each run typed", () => {
    const runs = parseRuns(fixture("workflow-list.json"));
    assert.equal(runs?.length, 3);
    assert.deepEqual(runs![0], {
      runId: "7a9e6022e0243b02e3e0fae10fa84f90", workflow: "cf-watch", version: 1, title: "cf-watch live-check/3a3c8f97730220ab926dd780ccf71a1a0021350c/cf-watch/",
      status: "completed", detail: null, startedAt: "2026-11-27T07:30:37.167Z", endedAt: "2026-11-27T07:30:39.578Z",
    });
  });

  test("the real `show --json` is a run with its steps", () => {
    const shown = parseRunShow(fixture("workflow-show.json"));
    assert.deepEqual(shown?.result, ["sent: [IMG] origin/main 3a3c8f9"]);
    assert.equal(shown?.run.runId, "7a9e6022e0243b02e3e0fae10fa84f90");
    assert.deepEqual(shown?.steps, [{ name: "watch", kind: "step", status: "completed", attempts: 1, threadId: null }]);
  });

  test("the real `show` of a run that does not exist is not a run: exit 1 and a sentence on stderr", () => {
    assert.equal(parseRunShow(fixture("workflow-show-missing.stdout")), null);
    assert.equal(fixture("workflow-show-missing.exit").trim(), "1");
    assert.match(fixture("workflow-show-missing.stderr") + fixture("workflow-show-missing.stdout"), /was not found/);
  });

  test("the adapter returns the recorded list when the CLI prints it", async () => {
    const scene = openReal();
    scene.printing(fixture("workflow-questions-open.json"));
    const result = await scene.port.openQuestions();
    assert.equal(result.ok && result.questions.length, 2);
  });
});

describe("parseRuns and parseRunShow", () => {
  const entry = (over: Record<string, unknown> = {}) => ({ runId: "r1", workflow: "cf", version: 6, title: "t", status: "running", detail: null, startedAt: "s", endedAt: null, ...over });

  test("a run keeps the fields cf reads and drops the rest; a missing optional field is a neutral value", () => {
    assert.deepEqual(parseRuns(JSON.stringify([{ ...entry(), pauses: 2, tags: ["x"] }, { runId: "r2", workflow: "cf-watch", status: "completed" }])), [
      { runId: "r1", workflow: "cf", version: 6, title: "t", status: "running", detail: null, startedAt: "s", endedAt: null },
      { runId: "r2", workflow: "cf-watch", version: 0, title: "", status: "completed", detail: null, startedAt: "", endedAt: null },
    ]);
  });

  test("an entry without a run id, a workflow or a status is skipped; anything that is not a list is no data", () => {
    assert.deepEqual(parseRuns(JSON.stringify([entry({ runId: "" }), entry({ workflow: undefined }), entry({ status: undefined }), "junk", entry()]))?.map((r) => r.runId), ["r1"]);
    for (const output of ["Error: no server", "{}", "", "null"]) assert.equal(parseRuns(output), null, output);
  });

  test("a shown run has its steps; a step without a name is skipped and attempts default to 1", () => {
    assert.deepEqual(parseRunShow(JSON.stringify({ run: entry(), steps: [{ name: "a", kind: "step", status: "completed", attempts: 3 }, { kind: "step" }, { name: "b" }] })), {
      run: { runId: "r1", workflow: "cf", version: 6, title: "t", status: "running", detail: null, startedAt: "s", endedAt: null },
      steps: [{ name: "a", kind: "step", status: "completed", attempts: 3, threadId: null }, { name: "b", kind: "", status: "", attempts: 1, threadId: null }],
      result: null,
    });
    assert.deepEqual(parseRunShow(JSON.stringify({ run: entry() }))?.steps, []);
  });

  test("the result of a run is what its body returned, null while it has none", () => {
    assert.deepEqual(parseRunShow(JSON.stringify({ run: entry({ result: { sum: 42 } }) }))?.result, { sum: 42 });
    assert.equal(parseRunShow(JSON.stringify({ run: entry({ result: 0 }) }))?.result, 0);
    assert.equal(parseRunShow(JSON.stringify({ run: entry({ result: null }) }))?.result, null);
    assert.equal(parseRunShow(JSON.stringify({ run: entry() }))?.result, null);
  });

  test("anything that is not an object with a run is no data", () => {
    for (const output of ["Workflow run x was not found.", "[]", "{}", "{\"run\":{}}", ""]) assert.equal(parseRunShow(output), null, output);
  });
});
