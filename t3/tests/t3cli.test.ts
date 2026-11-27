// The t3 CLI port on the fake and on the real adapter (a stub `t3` script), the parser's cases, and the recorded T3 outputs.
import assert from "node:assert/strict";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, describe, test } from "node:test";

import { createT3Cli, parseQuestions, type T3Question } from "../workflows/lib/ports/t3cli.ts";
import { questionsContract, type QuestionsScene } from "./contract/t3cli.contract.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";

const FIXTURES = new URL("./fixtures/t3/0.1.12/", import.meta.url);
const fixture = (name: string): string => readFileSync(new URL(name, FIXTURES), "utf8");

questionsContract({ name: "fake", open: () => new FakeT3Cli() });

const tmp = mkdtempSync(join(tmpdir(), "cf-t3cli-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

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

  test("the adapter returns the recorded list when the CLI prints it", async () => {
    const scene = openReal();
    scene.printing(fixture("workflow-questions-open.json"));
    const result = await scene.port.openQuestions();
    assert.equal(result.ok && result.questions.length, 2);
  });
});
