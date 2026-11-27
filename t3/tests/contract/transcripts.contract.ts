// The contract of the transcripts port (cf-ports 4a.3): one suite, run on the fake and on the real adapter
// (t3/tests/transcripts.test.ts). What spend.ts may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import type { TranscriptsPort, UsageLine } from "../../workflows/lib/ports/transcripts.ts";

// A transcript file the test lays out: `file` is relative to the project dir (`s1.jsonl`, `s1/subagents/a.jsonl`).
export type TranscriptScene = {
  readonly root: string;
  readonly port: TranscriptsPort;
  put(dir: string, file: string, lines: ReadonlyArray<string>, mtime?: string): void;
  putUnreadable(dir: string, file: string): void;
  // `<dir>/<session>/subagents` exists but is not a directory, so listing it fails.
  putUnlistableSubagents(dir: string, session: string): void;
  // A path that exists but is not a directory, to use as the projects root.
  unlistableRoot(): string;
};

export type TranscriptSubject = { readonly name: string; readonly open: () => TranscriptScene };

export const FIXTURE_SESSION = new URL("../fixtures/claude/2.1.322/session.jsonl", import.meta.url);

const TODAY_START = Date.parse("2026-11-26T16:00:00Z");
const BEFORE_TODAY = "2026-11-26T15:00:00Z";
const AFTER_START = "2026-11-26T17:00:00Z";
const DIR_108 = "-w-code-factory-cf-T-0108-x-aaaa";
const DIR_109 = "-w-code-factory-cf-T-0109-x-bbbb";

const shown = (lines: ReadonlyArray<UsageLine>): string[] => lines.map((l) => `${l.task} ${l.line}`).sort();

export const transcriptsContract = (subject: TranscriptSubject): void => {
  describe(`transcripts port: ${subject.name}`, () => {
    const read = (scene: TranscriptScene, since: number, taskIds: ReadonlyArray<string>) =>
      shown(scene.port.usageLines({ root: scene.root, since, taskIds }));

    test("a wanted task's lines come back tagged with the task, in file order", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["one", "two", "three"]);
      assert.deepEqual(scene.port.usageLines({ root: scene.root, since: Infinity, taskIds: ["T-0108"] }), [
        { task: "T-0108", line: "one" },
        { task: "T-0108", line: "two" },
        { task: "T-0108", line: "three" },
      ]);
    });

    test("lines are returned as written: garbage stays, blank lines and the trailing newline do not", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["{\"a\":1}", "garbage", "", "{\"b\":2}", ""]);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 garbage", "T-0108 {\"a\":1}", "T-0108 {\"b\":2}"].sort());
    });

    test("a wanted task is read whatever the age of its files", () => {
      const scene = subject.open();
      scene.put(DIR_108, "old.jsonl", ["old"], "2020-01-01T00:00:00Z");
      assert.deepEqual(read(scene, TODAY_START, ["T-0108"]), ["T-0108 old"]);
    });

    test("with since = Infinity only the wanted tasks are read", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["mine"], AFTER_START);
      scene.put(DIR_109, "s2.jsonl", ["other"], AFTER_START);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 mine"]);
    });

    test("another cf task's file is read when it was modified at or after `since`, and skipped before it", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["mine"], BEFORE_TODAY);
      scene.put(DIR_109, "late.jsonl", ["late"], AFTER_START);
      scene.put(DIR_109, "exact.jsonl", ["exact"], "2026-11-26T16:00:00Z");
      scene.put(DIR_109, "early.jsonl", ["early"], BEFORE_TODAY);
      assert.deepEqual(read(scene, TODAY_START, ["T-0108"]), ["T-0108 mine", "T-0109 exact", "T-0109 late"]);
    });

    test("only dirs of cf task worktrees are read; T-0108 does not match T-01081", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["a"], AFTER_START);
      scene.put("-w-code-factory-cf-T-01081-x-cccc", "s3.jsonl", ["b"], AFTER_START);
      scene.put("-factory-repos-code-factory", "s5.jsonl", ["c"], AFTER_START);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 a"]);
      assert.deepEqual(read(scene, TODAY_START, ["T-0108"]), ["T-0108 a", "T-01081 b"]);
    });

    test("subagent transcripts of a session are read too; other nested files and other extensions are not", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["main"]);
      scene.put(DIR_108, "s1/subagents/agent-1.jsonl", ["sub"]);
      scene.put(DIR_108, "s1/subagents/notes.txt", ["note"]);
      scene.put(DIR_108, "s1/other/agent-2.jsonl", ["elsewhere"]);
      scene.put(DIR_108, "readme.md", ["doc"]);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 main", "T-0108 sub"]);
    });

    test("a subagent file older than `since` of another task is skipped like any other file", () => {
      const scene = subject.open();
      scene.put(DIR_109, "s1/subagents/agent-1.jsonl", ["old"], BEFORE_TODAY);
      scene.put(DIR_109, "s1/subagents/agent-2.jsonl", ["new"], AFTER_START);
      assert.deepEqual(read(scene, TODAY_START, []), ["T-0109 new"]);
    });

    test("a file that cannot be read counts as empty and the others are still read", () => {
      const scene = subject.open();
      scene.putUnreadable(DIR_108, "broken.jsonl");
      scene.put(DIR_108, "s1.jsonl", ["fine"]);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 fine"]);
    });

    test("a subagents dir that cannot be listed counts as empty and the session's own file is still read", () => {
      const scene = subject.open();
      scene.put(DIR_108, "s1.jsonl", ["main"]);
      scene.putUnlistableSubagents(DIR_108, "s1");
      scene.put(DIR_108, "s2/subagents/agent-1.jsonl", ["sub"]);
      assert.deepEqual(read(scene, Infinity, ["T-0108"]), ["T-0108 main", "T-0108 sub"]);
    });

    test("a root that cannot be listed gives no lines", () => {
      const scene = subject.open();
      assert.deepEqual(scene.port.usageLines({ root: scene.unlistableRoot(), since: 0, taskIds: ["T-0108"] }), []);
    });

    test("a root that does not exist, and a root with no task dirs, give no lines", () => {
      const scene = subject.open();
      assert.deepEqual(scene.port.usageLines({ root: "/no/such/dir", since: 0, taskIds: ["T-0108"] }), []);
      scene.put("-factory-repos-code-factory", "s5.jsonl", ["c"]);
      assert.deepEqual(read(scene, 0, ["T-0108"]), []);
    });

    test("a recorded Claude Code session comes back line for line", () => {
      const scene = subject.open();
      const recorded = readFileSync(FIXTURE_SESSION, "utf8").split("\n").filter((line) => line !== "");
      scene.put(DIR_108, "session.jsonl", recorded);
      assert.deepEqual(scene.port.usageLines({ root: scene.root, since: Infinity, taskIds: ["T-0108"] }).map((l) => l.line), recorded);
    });
  });
};
