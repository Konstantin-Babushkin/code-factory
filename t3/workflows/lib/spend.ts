// Reads Claude Code transcripts for the spend limits (L55). The only I/O of that feature; the
// parsing, pricing and summing are in policy.ts, passed in so cf.ts and `cf spend` share one copy
// and a policy hot reload (cf.ts imports both with the mtime in the URL) reaches this file too.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

type Policy = typeof import("./policy.ts");
type Watch = typeof import("./watch.ts");

export const CLAUDE_PROJECTS = join(homedir(), ".claude", "projects");

export type SpendQuery = {
  readonly root: string;
  readonly now: number;
  readonly timeZone: string;
  readonly prices: import("./policy.ts").PriceTable;
  readonly taskIds: ReadonlyArray<string>;
  readonly isDayNeeded: boolean;
};

const subdirs = (dir: string): string[] => {
  try {
    return readdirSync(dir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
  } catch {
    return [];
  }
};

// <dir>/<session>.jsonl, plus <dir>/<session>/subagents/*.jsonl (their usage is billed too; a
// message listed twice is deduplicated by id).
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
    return readFileSync(path, "utf8").split("\n");
  } catch {
    return [];
  }
};

// Only dirs of cf worktrees are opened. Without a day limit only the wanted tasks' dirs are read;
// with one, every cf dir, but only files modified since the local day started.
export const readSpend = (p: Policy, q: SpendQuery) => {
  const dirStart = q.isDayNeeded ? p.dayBounds(q.now, q.timeZone).start : Infinity;
  const usages: import("./policy.ts").TaggedUsage[] = [];
  if (existsSync(q.root)) {
    for (const dir of subdirs(q.root)) {
      const task = p.taskDirId(dir);
      if (task === null) continue;
      const isWanted = q.taskIds.includes(task);
      if (!isWanted && !q.isDayNeeded) continue;
      for (const file of transcripts(join(q.root, dir))) {
        if (!isWanted && mtimeMs(file) < dirStart) continue;
        for (const line of linesOf(file)) {
          const u = p.parseUsageLine(line);
          if (u !== null) usages.push({ ...u, task });
        }
      }
    }
  }
  return p.spendOf(usages, q.prices, q.taskIds, q.now, q.timeZone);
};

const jsonOrNull = (path: string): unknown => {
  try {
    return JSON.parse(readFileSync(path, "utf8"));
  } catch {
    return null;
  }
};

// Time zone from config/alerts.json and prices from the optional config/prices.json; a missing or
// unreadable file means the defaults.
export const spendSettings = (p: Policy, w: Watch, configDir: string) => ({
  timeZone: w.alertSettings(jsonOrNull(join(configDir, "alerts.json"))).timezone,
  prices: p.priceTable(jsonOrNull(join(configDir, "prices.json"))),
});
