// An in-memory T3 server log (cf-ports task 7): the T3LogPort over rotated files the test puts there. It models what
// the contract (tests/contract/t3log.contract.ts) pins and nothing else; the same contract runs on the real adapter, so a
// behaviour this fake has wrong fails there.
import type { T3LogEvent, T3LogPort, T3LogQuery } from "../../workflows/lib/ports/t3log.ts";
import type { T3LogScene } from "../contract/t3log.contract.ts";

// What the contract pins: a file modified up to 2 s before the query time is still read.
const SLACK_MS = 2000;
type StoredFile = { readonly events: ReadonlyArray<T3LogEvent>; readonly mtimeMs: number };

export class FakeT3Log implements T3LogPort, T3LogScene {
  readonly port: T3LogPort = this;
  readonly unlistable: T3LogPort = { events: () => [] };
  private readonly files = new Map<string, StoredFile>();

  put(file: string, events: ReadonlyArray<T3LogEvent>, modified?: string): void {
    this.files.set(file, { events, mtimeMs: modified ? Date.parse(modified) : Date.now() });
  }

  // Lines that are not events add none.
  putNoise(file: string): void {
    this.put(file, []);
  }

  // An unreadable file adds none.
  putUnreadable(file: string): void {
    this.put(file, []);
  }

  events({ modifiedSinceMs }: T3LogQuery): ReadonlyArray<T3LogEvent> {
    return [...this.files]
      .filter(([name, file]) => name.startsWith("server.trace.ndjson") && file.mtimeMs >= modifiedSinceMs - SLACK_MS)
      .flatMap(([, file]) => file.events)
      .sort((a, b) => a.atMs - b.atMs);
  }
}
