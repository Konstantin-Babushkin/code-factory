import assert from "node:assert/strict";
import { mkdirSync, utimesSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, test } from "node:test";

import * as budget from "../workflows/lib/budget.ts";
import { DEFAULT_PRICES } from "../workflows/lib/budget.ts";
import * as watch from "../workflows/lib/watch.ts";
import { createHost } from "../workflows/lib/ports/host.ts";
import { createTranscripts } from "../workflows/lib/ports/transcripts.ts";
import { readSpend as readSpendFrom, spendSettings } from "../workflows/lib/spend.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";
import { FakeTranscripts } from "./fakes/transcripts.ts";
import { at, line, SG } from "./transcript-lines.ts";

const transcripts = createTranscripts(budget.taskDirId);
const host = createHost({ log: () => {} });
const readSpend = (p: typeof budget, q: Parameters<typeof readSpendFrom>[2]) => readSpendFrom(p, transcripts, q);

after(removeTempDirs);

const fixture = () => {
  const root = makeTempDir("cf-spend-");
  const put = (dir: string, file: string, lines: ReadonlyArray<string>, mtime?: string) => {
    const d = join(root, dir);
    mkdirSync(d, { recursive: true });
    const f = join(d, file);
    writeFileSync(f, lines.join("\n"));
    if (mtime) utimesSync(f, new Date(mtime), new Date(mtime));
  };
  return { root, put };
};
const out1m = (id: string, iso: string, model = "claude-opus-5-5") =>
  line({ timestamp: iso }, { output_tokens: 1e6, input_tokens: 0, cache_creation_input_tokens: 0, cache_read_input_tokens: 0, cache_creation: undefined })
    .replace('"id":"msg_1"', `"id":"${id}"`).replace("claude-opus-5-5", model);

test("readSpend reads only the wanted task dirs, skips bad lines, dedupes, reads subagents", () => {
  const { root, put } = fixture();
  const now = at("2026-11-26T17:10:00Z");
  put("-w-code-factory-cf-T-0108-x-aaaa", "s1.jsonl", [out1m("a", "2026-11-26T10:00:00Z"), out1m("a", "2026-11-26T10:00:01Z"), "garbage", ""]);
  put("-w-code-factory-cf-T-0108-x-bbbb", "s2.jsonl", [out1m("b", "2026-11-25T10:00:00Z")]);
  put("-w-code-factory-cf-T-0108-x-aaaa/s1/subagents", "agent-1.jsonl", [out1m("c", "2026-11-26T11:00:00Z", "claude-sonnet-5-5")]);
  put("-w-code-factory-cf-T-01081-x-cccc", "s3.jsonl", [out1m("d", "2026-11-26T10:00:00Z")]);
  put("-w-code-factory-cf-T-0109-x-dddd", "s4.jsonl", [out1m("e", "2026-11-26T10:00:00Z")]);
  put("-factory-repos-code-factory", "s5.jsonl", [out1m("f", "2026-11-26T10:00:00Z")]);
  const s = readSpend(budget, { root, now, timeZone: SG, prices: DEFAULT_PRICES, taskIds: ["T-0108"], isDayNeeded: false });
  assert.equal(s.tasks["T-0108"], 20 + 20 + 10); // a, b (opus 1M output = $20) and c (sonnet = $10)
  assert.deepEqual(s.unknownModels, []);
});

test("readSpend with a day limit adds every cf task dir of today and skips files from before it", () => {
  const { root, put } = fixture();
  const now = at("2026-11-26T17:10:00Z"); // the 27th in Singapore, which began at 16:00Z
  put("-w-code-factory-cf-T-0108-x-aaaa", "s1.jsonl", [out1m("a", "2026-11-26T10:00:00Z"), out1m("b", "2026-11-26T16:30:00Z")]);
  put("-w-code-factory-cf-T-0109-x-bbbb", "s2.jsonl", [out1m("c", "2026-11-26T17:00:00Z")], "2026-11-26T17:00:00Z");
  put("-w-code-factory-cf-T-0105-x-cccc", "old.jsonl", [out1m("d", "2026-11-26T17:00:00Z")], "2026-11-20T00:00:00Z"); // stale mtime: skipped
  put("-factory-repos-code-factory", "s5.jsonl", [out1m("f", "2026-11-26T17:00:00Z")]);
  const s = readSpend(budget, { root, now, timeZone: SG, prices: DEFAULT_PRICES, taskIds: ["T-0108"], isDayNeeded: true });
  assert.equal(s.tasks["T-0108"], 40);
  assert.equal(s.dayUsd, 40); // b of T-0108 and c of T-0109
});

test("readSpend: a missing projects dir is zero spend", () => {
  const s = readSpend(budget, { root: "/no/such/dir", now: 0, timeZone: SG, prices: DEFAULT_PRICES, taskIds: ["T-0001"], isDayNeeded: true });
  assert.deepEqual(s, { tasks: { "T-0001": 0 }, dayUsd: 0, unknownModels: [] });
});

test("spendSettings: defaults without config, time zone and prices from it", () => {
  const { root, put } = fixture();
  assert.equal(spendSettings(budget, watch, host, join(root, "nope")).timeZone, "Asia/Singapore");
  put("cfg", "alerts.json", [JSON.stringify({ timezone: "UTC" })]);
  put("cfg", "prices.json", [JSON.stringify({ "x-model": { input: 1, output: 2 } })]);
  const s = spendSettings(budget, watch, host, join(root, "cfg"));
  assert.equal(s.timeZone, "UTC");
  assert.equal(s.prices["x-model"].output, 2);
});

test("readSpend asks the port for the wanted tasks only without a day limit, and for files since the local day start with one", () => {
  const fake = new FakeTranscripts(budget.taskDirId);
  const now = at("2026-11-26T17:10:00Z");
  const query = { root: fake.root, now, timeZone: SG, prices: DEFAULT_PRICES, taskIds: ["T-0108"] };
  readSpendFrom(budget, fake, { ...query, isDayNeeded: false });
  readSpendFrom(budget, fake, { ...query, isDayNeeded: true });
  assert.deepEqual(fake.queries, [
    { root: fake.root, since: Infinity, taskIds: ["T-0108"] },
    { root: fake.root, since: at("2026-11-26T16:00:00Z"), taskIds: ["T-0108"] },
  ]);
});

test("readSpend sums what the port returns and drops lines that are not usage", () => {
  const fake = new FakeTranscripts(budget.taskDirId);
  fake.put("-w-code-factory-cf-T-0108-x-aaaa", "s1.jsonl", [out1m("a", "2026-11-26T10:00:00Z"), "garbage", line({ type: "user" })]);
  const s = readSpendFrom(budget, fake, { root: fake.root, now: at("2026-11-26T17:10:00Z"), timeZone: SG, prices: DEFAULT_PRICES, taskIds: ["T-0108"], isDayNeeded: false });
  assert.equal(s.tasks["T-0108"], 20);
});
