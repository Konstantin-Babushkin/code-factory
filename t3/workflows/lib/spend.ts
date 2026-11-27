// The spend limits (L55) as one composition: the transcripts port gives the usage lines, budget.ts parses and sums
// them. Both come in as arguments so cf.ts and `cf spend` share one copy and a budget hot reload (cf.ts imports both
// with the mtime in the URL) reaches this file too. No I/O here: the optional config JSON comes through the host port.
import type { HostPort } from "./ports/host.ts";
import type { TranscriptsPort } from "./ports/transcripts.ts";

type Budget = typeof import("./budget.ts");
type Watch = typeof import("./watch.ts");

export type SpendQuery = {
  readonly root: string;
  readonly now: number;
  readonly timeZone: string;
  readonly prices: import("./budget.ts").PriceTable;
  readonly taskIds: ReadonlyArray<string>;
  readonly isDayNeeded: boolean;
};

export const readSpend = (p: Budget, transcripts: TranscriptsPort, q: SpendQuery) => {
  const since = q.isDayNeeded ? p.dayBounds(q.now, q.timeZone).start : Infinity;
  const usages: import("./budget.ts").TaggedUsage[] = [];
  for (const { task, line } of transcripts.usageLines({ root: q.root, since, taskIds: q.taskIds })) {
    const u = p.parseUsageLine(line);
    if (u !== null) usages.push({ ...u, task });
  }
  return p.spendOf(usages, q.prices, q.taskIds, q.now, q.timeZone);
};

// Time zone from config/alerts.json and prices from the optional config/prices.json; a missing or
// unreadable file means the defaults.
export const spendSettings = (p: Budget, w: Watch, host: HostPort, configDir: string) => {
  const jsonOrNull = (name: "alerts.json" | "prices.json"): unknown => {
    const read = host.configJson(configDir, name);
    return read.ok ? read.value : null;
  };
  return {
    timeZone: w.alertSettings(jsonOrNull("alerts.json")).timezone,
    prices: p.priceTable(jsonOrNull("prices.json")),
  };
};
