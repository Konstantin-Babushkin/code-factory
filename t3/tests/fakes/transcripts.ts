// An in-memory Claude projects dir (cf-ports task 9): the TranscriptsPort over files the test puts there. It models
// what the contract (tests/contract/transcripts.contract.ts) pins and nothing else; the same contract runs on the
// real adapter, so a behaviour this fake has wrong fails there.
import type { TaskDirId, TranscriptQuery, TranscriptsPort, UsageLine } from "../../workflows/lib/ports/transcripts.ts";
import type { TranscriptScene } from "../contract/transcripts.contract.ts";

type StoredFile = { readonly path: string; readonly lines: ReadonlyArray<string> | null; readonly mtimeMs: number };

const IS_TRANSCRIPT_PATH = /^([^/]+\.jsonl|[^/]+\/subagents\/[^/]+\.jsonl)$/;

export class FakeTranscripts implements TranscriptsPort, TranscriptScene {
  readonly root = "/fake/claude/projects";
  readonly port: TranscriptsPort = this;
  readonly queries: TranscriptQuery[] = [];
  private readonly dirs = new Map<string, StoredFile[]>();
  private readonly taskDirId: TaskDirId;

  constructor(taskDirId: TaskDirId) {
    this.taskDirId = taskDirId;
  }

  put(dir: string, file: string, lines: ReadonlyArray<string>, mtime?: string): void {
    this.store(dir, { path: file, lines, mtimeMs: mtime ? Date.parse(mtime) : Date.now() });
  }

  putUnreadable(dir: string, file: string): void {
    this.store(dir, { path: file, lines: null, mtimeMs: Date.now() });
  }

  // Nothing is stored: a subagents dir that cannot be listed holds no transcripts.
  putUnlistableSubagents(): void {}

  unlistableRoot(): string {
    return `${this.root}/not-a-dir`;
  }

  usageLines(query: TranscriptQuery): ReadonlyArray<UsageLine> {
    this.queries.push(query);
    if (query.root !== this.root) return [];
    const out: UsageLine[] = [];
    for (const [dir, files] of this.dirs) {
      const task = this.taskDirId(dir);
      if (task === null) continue;
      const isWanted = query.taskIds.includes(task);
      for (const file of files) {
        if (!IS_TRANSCRIPT_PATH.test(file.path)) continue;
        if (!isWanted && !(file.mtimeMs >= query.since)) continue;
        for (const line of file.lines ?? []) if (line !== "") out.push({ task, line });
      }
    }
    return out;
  }

  private store(dir: string, file: StoredFile): void {
    this.dirs.set(dir, [...(this.dirs.get(dir) ?? []), file]);
  }
}
