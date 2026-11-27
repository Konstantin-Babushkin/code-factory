// The transcripts port (cf-ports task 9, L55, L59): the Claude Code transcripts under ~/.claude/projects, read as
// raw lines tagged with the task they belong to. This is the only file that reads them from disk; parsing, dedupe,
// pricing and summing are pure and live in budget.ts. The real adapter and the fake (t3/tests/fakes/transcripts.ts)
// run one contract suite (t3/tests/contract/transcripts.contract.ts).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export type UsageLine = { readonly task: string; readonly line: string };

export type TranscriptQuery = {
  readonly root: string;
  // Dirs of tasks outside `taskIds` are read only for files modified at or after this instant (ms); Infinity reads none.
  readonly since: number;
  readonly taskIds: ReadonlyArray<string>;
};

export interface TranscriptsPort {
  usageLines(query: TranscriptQuery): ReadonlyArray<UsageLine>;
}

// Maps a project dir name to the cf task id of its worktree, or null for any other dir. Injected from budget.ts so a
// budget hot reload (cf.ts imports it with the mtime in the URL) reaches this file too.
export type TaskDirId = (dirName: string) => string | null;

export const CLAUDE_PROJECTS = join(homedir(), ".claude", "projects");

const subdirs = (dir: string): string[] => {
  try {
    return readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
  } catch {
    return [];
  }
};

// <dir>/<session>.jsonl, plus <dir>/<session>/subagents/*.jsonl (their usage is billed too; a message listed
// twice is deduplicated by id in budget.ts).
const transcripts = (dir: string): string[] => {
  const files: string[] = [];
  const add = (d: string) => {
    try {
      for (const f of readdirSync(d)) if (f.endsWith(".jsonl")) files.push(join(d, f));
    } catch {
      // an unreadable dir counts as empty
    }
  };
  add(dir);
  for (const s of subdirs(dir)) add(join(dir, s, "subagents"));
  return files;
};

const mtimeMs = (path: string): number => {
  try {
    return statSync(path).mtimeMs;
  } catch {
    return 0;
  }
};

const linesOf = (path: string): string[] => {
  try {
    return readFileSync(path, "utf8").split("\n").filter((line) => line !== "");
  } catch {
    return [];
  }
};

// Only dirs of cf worktrees are opened. Without a day limit (since = Infinity) only the wanted tasks' dirs are
// read; with one, every cf dir, but only files modified since then.
export const createTranscripts = (taskDirId: TaskDirId): TranscriptsPort => ({
  usageLines: ({ root, since, taskIds }) => {
    const out: UsageLine[] = [];
    for (const dir of subdirs(root)) {
      const task = taskDirId(dir);
      if (task === null) continue;
      const isWanted = taskIds.includes(task);
      if (!isWanted && since === Infinity) continue;
      for (const file of transcripts(join(root, dir))) {
        if (!isWanted && mtimeMs(file) < since) continue;
        for (const line of linesOf(file)) out.push({ task, line });
      }
    }
    return out;
  },
});
