// The transcripts port on the fake and on a real temp dir, the recorded Claude Code fixtures, and the pin check.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { after, test } from "node:test";

import { parseUsageLine, taskDirId } from "../workflows/lib/budget.ts";
import { createTranscripts } from "../workflows/lib/ports/transcripts.ts";
import { FIXTURE_SESSION, transcriptsContract, type TranscriptScene } from "./contract/transcripts.contract.ts";
import { FakeTranscripts } from "./fakes/transcripts.ts";

transcriptsContract({ name: "fake", open: () => new FakeTranscripts(taskDirId) });

const tmp = mkdtempSync(join(tmpdir(), "cf-transcripts-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const openReal = (): TranscriptScene => {
  const root = mkdtempSync(join(tmp, "projects-"));
  return {
    root,
    port: createTranscripts(taskDirId),
    put: (dir, file, lines, mtime) => {
      const path = join(root, dir, file);
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, lines.join("\n"));
      if (mtime) utimesSync(path, new Date(mtime), new Date(mtime));
    },
    putUnreadable: (dir, file) => mkdirSync(join(root, dir, file), { recursive: true }),
    putUnlistableSubagents: (dir, session) => {
      mkdirSync(join(root, dir, session), { recursive: true });
      writeFileSync(join(root, dir, session, "subagents"), "");
    },
    unlistableRoot: () => {
      const path = join(root, "a-file");
      writeFileSync(path, "");
      return path;
    },
  };
};
transcriptsContract({ name: "real, on a temp dir", open: openReal });

test("the usage parser reads the recorded session: a message repeated per content block is parsed twice (dedupe is budget's), a user line is not usage", () => {
  const parsed = readFileSync(FIXTURE_SESSION, "utf8").split("\n").map(parseUsageLine);
  assert.equal(parsed[0], null, "a user line has no usage");
  const usages = parsed.filter((u) => u !== null);
  assert.deepEqual(
    usages.map((u) => [u.id, u.model, u.input, u.output, u.write5m, u.write1h, u.read]),
    [
      ["msg_011ChReguUT7eiSpzd8niuxk", "claude-opus-5-5", 2, 221, 0, 776, 110371],
      ["msg_011ChReguUT7eiSpzd8niuxk", "claude-opus-5-5", 2, 221, 0, 776, 110371],
      ["msg_011ChRnLvx8JWu3BvLBGZTeZ", "claude-sonnet-5-5", 2, 123, 0, 75313, 25140],
      ["msg_011ChSUqGnAYa3m6ZSLQd5iT", "claude-haiku-5-5", 2, 251, 0, 14506, 13957],
      ["02c7cc35-ac4b-413f-be89-fde225baeb87", "<synthetic>", 0, 0, 0, 0, 0],
    ],
  );
});
