import assert from "node:assert/strict";
import { test } from "node:test";

import * as debt from "../workflows/lib/debt.ts";

const { debtBrief, debtFeedLine, debtFeedPass, debtReportLines, debtRunState, debtStalled, debtTitle, debtToStart, parseDebtItem, readConfig } = debt;

const keyOf = (f: string) => `cf/r/debt/${f}/`;
const D = "d/";
const item = (severity?: string, effort?: string, date?: string): string =>
  ["# T", severity ? `Severity: ${severity}` : "", effort ? `Effort: ${effort}` : "", date ? `Date: ${date}` : ""].join("\n");
const order = (
  items: Record<string, string>, prefer?: "severity" | "effort", maxQueued = 99,
): ReadonlyArray<string> =>
  debtToStart({ files: Object.keys(items), texts: new Map(Object.entries(items)), startedKeys: new Set(), keyOf, queued: 0, maxQueued, prefer });

test("parseDebtItem severity: first word, case-insensitive, unknown is null", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Severity: must", "must"],
    [" severity:   BLOCKER ", "blocker"],
    ["Severity: nice (for now)", "nice"],
    ["Severity: <blocker | must | nice>", null],
    ["Severity: urgent", null],
    ["Severity:", null],
    ["no label here", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).severity, want, line);
});

test("parseDebtItem effort", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Effort: low", "low"],
    ["Effort: high", "high"],
    ["Severity: must", null],
    ["Effort: <low | high>", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).effort, want, line);
});

test("parseDebtItem filed date: ISO prefix of the value, else null", () => {
  const cases: ReadonlyArray<[string, string | null]> = [
    ["Date: 2026-11-09", "2026-11-09"],
    ["Date: 2026-11-09 (filed late)", "2026-11-09"],
    ["Date: soon", null],
    ["Date: YYYY-MM-DD", null],
    ["Date: 2026-13-45", null],
    ["Date: 2026-02-30", null],
  ];
  for (const [line, want] of cases) assert.equal(parseDebtItem(`# T\n${line}\n`).filed, want, line);
});

test("parseDebtItem: first matching line wins; label only mid-text is ignored", () => {
  assert.equal(parseDebtItem("# T\nSeverity: nice\nSeverity: blocker\n").severity, "nice");
  assert.equal(parseDebtItem("see Severity: must here\n").severity, null);
});

test("debtToStart: unstarted markdown items, up to the cap", () => {
  const files = ["d/b.md", "d/a.md", "d/TEMPLATE.txt", "d/c.md"];
  const texts = new Map(files.map((f) => [f, item("must", "low")] as [string, string]));
  const started = new Set([keyOf("d/a.md")]);
  const input = { files, texts, startedKeys: started, keyOf };
  assert.deepEqual(debtToStart({ ...input, queued: 0, maxQueued: 1 }), ["d/b.md"]);
  assert.deepEqual(debtToStart({ ...input, queued: 0, maxQueued: 5 }), ["d/b.md", "d/c.md"]);
  assert.deepEqual(debtToStart({ ...input, queued: 1, maxQueued: 1 }), []);
  assert.deepEqual(debtToStart({ ...input, queued: 3, maxQueued: 1 }), []);
});

test("debtToStart skips files with no text", () => {
  const texts = new Map([["d/b.md", item()]]);
  assert.deepEqual(debtToStart({ files: ["d/a.md", "d/b.md"], texts, startedKeys: new Set(), keyOf, queued: 0, maxQueued: 5 }), ["d/b.md"]);
});

test("debtToStart ranks by severity, then effort, then oldest date, then path", () => {
  const items = {
    [`${D}blocker-high.md`]: item("blocker", "high"),
    [`${D}must-low.md`]: item("must", "low"),
    [`${D}blocker-low.md`]: item("blocker", "low"),
    [`${D}nice-none.md`]: item("nice"),
    [`${D}none-low.md`]: item(undefined, "low"),
  };
  const want = ["blocker-low", "blocker-high", "must-low", "nice-none", "none-low"].map((n) => `${D}${n}.md`);
  assert.deepEqual(order(items), want);
  assert.deepEqual(order(items, "severity"), want);
  assert.deepEqual(order(items, "severity", 1), [want[0]]);
});

test("debtToStart: equal ranks pick the older date; a missing date sorts after any date", () => {
  const items = {
    [`${D}0-undated.md`]: item("must", "low"),
    [`${D}a-newer.md`]: item("must", "low", "2026-02-01"),
    [`${D}b-older.md`]: item("must", "low", "2026-01-01"),
  };
  assert.deepEqual(order(items), [`${D}b-older.md`, `${D}a-newer.md`, `${D}0-undated.md`]);
});

test("debtToStart: a full tie falls back to path order", () => {
  assert.deepEqual(order({ [`${D}b.md`]: item(), [`${D}a.md`]: item() }), [`${D}a.md`, `${D}b.md`]);
});

test("debtToStart prefer=effort: low, high, missing, then severity", () => {
  const items = {
    [`${D}must-high.md`]: item("must", "high"),
    [`${D}nice-low.md`]: item("nice", "low"),
    [`${D}blocker-none.md`]: item("blocker"),
    [`${D}blocker-low.md`]: item("blocker", "low"),
  };
  assert.deepEqual(
    order(items, "effort"),
    ["blocker-low", "nice-low", "must-high", "blocker-none"].map((n) => `${D}${n}.md`),
  );
});

test("debtToStart with no items picks nothing", () => {
  assert.deepEqual(order({}), []);
});

test("debtTitle", () => {
  assert.equal(debtTitle("d/2026-x.md", "Severity: must\n# Flaky rebase\nbody"), "Flaky rebase");
  assert.equal(debtTitle("d/2026-x.md", "no heading"), "2026-x");
});

test("debtRunState counts only live runs of this repo's debt keys", () => {
  const runs = [
    { id: "1", key: "cf/r/debt/d/a.md/" },
    { id: "2", key: "cf/r/debt/d/b.md/" },
    { id: "3", key: "cf/other/debt/d/a.md/" },
    { id: "4", key: "cf/ab/debt/d/a.md/" },
    { id: "5", key: "cf/r/T-1/" },
    { id: "6", key: null },
    { id: "7" },
  ];
  const cases: ReadonlyArray<[string, ReadonlyArray<string>, string, number]> = [
    ["live debt runs of the repo", ["1", "2", "3"], "r", 2],
    ["an ended run is not queued", ["2"], "r", 1],
    ["a repo whose name is a prefix of another", ["1", "4"], "a", 0],
    ["the other repo with a longer name", ["1", "4"], "ab", 1],
    ["a live non-debt run and keyless runs", ["5", "6", "7"], "r", 0],
    ["no live runs", [], "r", 0],
  ];
  for (const [name, live, repo, want] of cases) assert.equal(debtRunState(runs, new Set(live), repo).queued, want, name);
});

test("debtRunState startedKeys has every run key, a keyless run as the empty string", () => {
  const state = debtRunState([{ id: "1", key: "cf/r/debt/d/a.md/" }, { id: "2" }, { id: "3", key: null }], new Set(), "r");
  assert.deepEqual([...state.startedKeys].sort(), ["", "cf/r/debt/d/a.md/"]);
  assert.deepEqual([...debtRunState([], new Set(), "r").startedKeys], []);
});

test("debtRunState: a live run at the PR review gate is not queued, one at another wait or ended is as before", () => {
  const runs = [
    { id: "1", key: "cf/r/debt/d/a.md/" },
    { id: "2", key: "cf/r/debt/d/b.md/" },
    { id: "3", key: "cf/r/debt/d/c.md/" },
    { id: "4", key: "cf/other/debt/d/a.md/" },
    { id: "5", key: "cf/r/T-1/" },
  ];
  const cases: ReadonlyArray<[string, ReadonlyArray<string>, ReadonlyArray<string>, number, number]> = [
    ["a live run at review does not count", ["1", "2"], ["1"], 1, 1],
    ["a live run not at review (spec, plan or failed ask) counts", ["1", "2"], [], 2, 0],
    ["an ended run at review is neither queued nor in review", ["1", "2"], ["3"], 2, 0],
    ["another repo's and a non-debt run in the reviewing set change nothing", ["1", "4", "5"], ["4", "5"], 1, 0],
    ["every live run at review", ["1", "2", "3"], ["1", "2", "3"], 0, 3],
  ];
  for (const [name, live, reviewing, queued, inReview] of cases) {
    const state = debtRunState(runs, new Set(live), "r", new Set(reviewing));
    assert.deepEqual([state.queued, state.inReview], [queued, inReview], name);
  }
});

test("debtRunState: startedKeys include a run at review", () => {
  const runs = [{ id: "1", key: "cf/r/debt/d/a.md/" }];
  assert.deepEqual([...debtRunState(runs, new Set(["1"]), "r", new Set(["1"])).startedKeys], ["cf/r/debt/d/a.md/"]);
});

test("debtFeedPass: three runs at review do not block feeding up to maxQueued, the same runs not at review do", () => {
  const files = ["d/a.md", "d/b.md", "d/c.md", "d/d.md", "d/e.md", "d/f.md"];
  const texts = new Map(files.map((f) => [f, item("must", "low")] as const));
  const runs = [run("1", "d/a.md", "waiting"), run("2", "d/b.md", "waiting"), run("3", "d/c.md", "waiting")];
  const base = { repo: "r", files, texts, runs, liveIds: new Set(["1", "2", "3"]), maxQueued: 3 };
  const atReview = debtFeedPass({ ...base, reviewingIds: new Set(["1", "2", "3"]) });
  assert.deepEqual(atReview.toStart, ["d/d.md", "d/e.md", "d/f.md"]);
  assert.deepEqual([atReview.queued, atReview.inReview], [0, 3]);
  const inWork = debtFeedPass(base);
  assert.deepEqual(inWork.toStart, []);
  assert.deepEqual([inWork.queued, inWork.inReview], [3, 0]);
});

test("debtFeedLine", () => {
  assert.equal(debtFeedLine("r", 1, 2, 3), "debt feed: r: queued 1 (review 2 not counted), maxQueued 3");
});

test("debtBrief tells the agent to move the item to the resolved dir next to the top active dir, never to delete it", () => {
  const cases: ReadonlyArray<[string, string]> = [
    ["docs/tech_debt/active/a.md", "docs/tech_debt/resolved/"],
    ["debt/active/a.md", "debt/resolved/"],
    ["active/a.md", "resolved/"],
    ["docs/tech_debt/active/ready/a.md", "docs/tech_debt/resolved/"],
    ["docs/tech_debt/active/ready/deep/a.md", "docs/tech_debt/resolved/"],
    ["docs/tech_debt/open/a.md", "docs/tech_debt/resolved/"],
  ];
  for (const [path, resolved] of cases) {
    const brief = debtBrief(path, "# T\nBody");
    assert.ok(brief.includes(`(${path})`), path);
    assert.ok(brief.includes("`Status: resolved`") && brief.includes("`Resolved in: <task id>`"), path);
    assert.ok(brief.includes("T-NNNN") && brief.includes("squash merge has no commit sha"), path);
    assert.ok(!brief.includes("line with the commit"), path);
    assert.ok(brief.includes(`\`git mv\` the file into \`${resolved}\``), path);
    assert.ok(brief.includes("`Status: wontfix`") && brief.includes("`Closed:"), path);
    assert.ok(!/remove the file/i.test(brief), path);
    assert.ok(brief.endsWith("\n\n# T\nBody"), path);
  }
});

test("readConfig returns the decoded value when the decoder accepts the raw config", () => {
  const decoded = readConfig((raw) => ({ ...(raw as object), checked: true }), { maxRunning: 2 });
  assert.deepEqual(decoded, { ok: true, value: { maxRunning: 2, checked: true } });
});

test("readConfig turns a decoder rejection into a reason instead of throwing", () => {
  const reject = (raw: unknown): never => {
    throw new Error(`expected a number, got ${JSON.stringify((raw as { maxRunning: unknown }).maxRunning)}`);
  };
  assert.deepEqual(readConfig(reject, { maxRunning: "2" }), { ok: false, reason: 'expected a number, got "2"' });
});

test("readConfig keeps a non-Error rejection as text", () => {
  const reject = (): never => {
    throw "bad";
  };
  assert.deepEqual(readConfig(reject, {}), { ok: false, reason: "bad" });
});

const FILES = ["d/a.md", "d/b.md", "d/c.md"];
const run = (id: string, file: string, status: string, tags: ReadonlyArray<string> = []) =>
  ({ id, key: keyOf(file), status, tags });

test("debtStalled reports listed items whose run ended, whatever the status", () => {
  const cases: ReadonlyArray<[string, string]> = [
    ["stopped", "stopped"],
    ["cancelled", "cancelled"],
    ["failed", "failed"],
    ["completed with the file left in place", "completed"],
  ];
  for (const [name, status] of cases) {
    const runs = [run("1", "d/a.md", status, ["cf", "r", "T-1", "debt"])];
    assert.deepEqual(debtStalled(runs, new Set(), FILES, keyOf), [{ path: "d/a.md", status, task: "T-1" }], name);
  }
});

test("debtStalled skips live runs, unstarted items, other repos' keys and files no longer listed", () => {
  const runs = [
    run("1", "d/a.md", "waiting"),
    run("3", "d/gone.md", "stopped"),
    { id: "4", key: "cf/other/debt/d/c.md/", status: "stopped", tags: [] },
    { id: "5", key: null, status: "stopped", tags: [] },
  ];
  assert.deepEqual(debtStalled(runs, new Set(["1"]), FILES, keyOf), []);
});

test("debtStalled gives a null task when the run has no T-NNNN tag and unknown when it has no status", () => {
  assert.deepEqual(debtStalled([{ id: "1", key: keyOf("d/a.md") }], new Set(), FILES, keyOf), [{ path: "d/a.md", status: "unknown", task: null }]);
});

test("a stalled item is not started again and does not count against maxQueued", () => {
  const runs = [run("1", "d/a.md", "stopped", ["T-1"]), run("2", "d/b.md", "waiting", ["T-2"])];
  const state = debtRunState(runs, new Set(["2"]), "r");
  const texts = new Map(FILES.map((f) => [f, item("must", "low")] as const));
  assert.equal(state.queued, 1);
  assert.deepEqual(debtToStart({ files: FILES, texts, ...state, keyOf, maxQueued: 2 }), ["d/c.md"]);
  assert.deepEqual(debtStalled(runs, new Set(["2"]), FILES, keyOf).map((s) => s.path), ["d/a.md"]);
});

test("debtFeedPass: a stopped item is reported, not started, and a pass with only stalled items has a report", () => {
  const texts = new Map([["d/a.md", item("must", "low")]]);
  const base = { repo: "r", files: ["d/a.md"], texts, liveIds: new Set<string>(), maxQueued: 1 };
  const pass = debtFeedPass({ ...base, runs: [run("1", "d/a.md", "stopped", ["T-1"])] });
  assert.deepEqual(pass.toStart, []);
  assert.deepEqual(pass.report, ["stalled: r: d/a.md T-1 stopped"]);
  assert.deepEqual(debtFeedPass({ ...base, files: [], texts: new Map(), runs: [] }).report, []);
});

test("debtFeedPass: stalled items take no slot, an unstarted one is started and reported with the stalled ones", () => {
  const files = ["d/a.md", "d/b.md"];
  const texts = new Map(files.map((f) => [f, item("must", "low")] as const));
  const pass = debtFeedPass({ repo: "r", files, texts, runs: [run("1", "d/a.md", "failed")], liveIds: new Set(), maxQueued: 1 });
  assert.deepEqual(pass.toStart, ["d/b.md"]);
  assert.deepEqual(pass.report, ["started: r: d/b.md", "stalled: r: d/a.md no task id failed"]);
});

test("debtReportLines lists started items and stalled ones as distinct lines", () => {
  assert.deepEqual(
    debtReportLines("r", ["d/c.md"], [{ path: "d/a.md", status: "stopped", task: "T-1" }, { path: "d/b.md", status: "completed", task: null }]),
    ["started: r: d/c.md", "stalled: r: d/a.md T-1 stopped", "stalled: r: d/b.md no task id completed"],
  );
  assert.deepEqual(debtReportLines("r", [], []), []);
});
