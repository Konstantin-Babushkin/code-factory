// cf-pr-sync (L81): the pure decisions as tables, the tick on the fake engine, and the whole chain against a cf@9 run waiting at `human-1`.
import assert from "node:assert/strict";
import { test } from "node:test";

import { createPrSyncTick, type PrSyncSchemas } from "../workflows/lib/pr-sync-tick.ts";
import * as policy from "../workflows/lib/policy.ts";
import type { ReviewQuestion, SyncRun, SyncState } from "../workflows/lib/policy.ts";
import type { PrState, ReadPrResult } from "../workflows/lib/ports/github.ts";
import type { Flow, RunInfo, Sch } from "../workflows/lib/ports/engine.ts";
import type { T3Question } from "../workflows/lib/ports/t3cli.ts";
import * as watch from "../workflows/lib/watch.ts";
import { bareEngine, BLOCK, type CrashPoint, type RunOutcome } from "./fakes/engine.ts";
import { FakeHost } from "./fakes/host.ts";
import { FakeT3Cli } from "./fakes/t3cli.ts";
import { baseConfig, runScenario, RUN_ID } from "./fakes/scenario.ts";

const PR = (n: number): string => `https://github.com/acme/app/pull/${n}`;
const link = (url: string) => [{ label: "Pull request", url }];
const run = (id: string, status = "waiting", tags: ReadonlyArray<string> = ["cf", "app", "T-1"]): SyncRun => ({ id, status, tags });
const question = (runId: string, name: string, url: string | null = PR(1)) => ({ runId, name, links: url === null ? [] : link(url) });
const review = (runId: string, name: string, url: string, repo = "app"): ReviewQuestion => ({ runId, name, url, repo });

test("reviewQuestions keeps `human-<k>` asks with a pull request link, of live cf runs", () => {
  const runs = [run("r1"), run("r2", "running"), run("r3", "completed"), run("r4", "waiting", ["other"]), run("r5", "waiting", ["cf"]), run("r6", "paused", ["cf", "web", "T-2"])];
  const cases: ReadonlyArray<[string, ReturnType<typeof question>, ReadonlyArray<ReviewQuestion>]> = [
    ["review gate of a waiting run", question("r1", "human-1"), [review("r1", "human-1", PR(1))]],
    ["a later round", question("r1", "human-12"), [review("r1", "human-12", PR(1))]],
    ["a running run", question("r2", "human-1"), [review("r2", "human-1", PR(1))]],
    ["a paused run, its own repo", question("r6", "human-1"), [review("r6", "human-1", PR(1), "web")]],
    ["an ended run", question("r3", "human-1"), []],
    ["a run that is not cf's (no cf tag)", question("r4", "human-1"), []],
    ["a cf run with no repo tag", question("r5", "human-1"), []],
    ["a run nobody listed", question("r9", "human-1"), []],
    ["the spec gate", question("r1", "spec-gate-1"), []],
    ["a failed-step ask", question("r1", "fail-implement"), []],
    ["`human-` with no round", question("r1", "human-"), []],
    ["a name that only contains the pattern", question("r1", "xhuman-1"), []],
    ["a name with a tail", question("r1", "human-1x"), []],
    ["no link", question("r1", "human-1", null), []],
    ["a link with another label", { runId: "r1", name: "human-1", links: [{ label: "CI", url: PR(1) }] }, []],
  ];
  for (const [why, q, want] of cases) assert.deepEqual(policy.reviewQuestions([q], runs), want, why);
  assert.deepEqual(policy.reviewQuestions([{ runId: "r1", name: "human-1", links: [{ label: "CI", url: "x" }, { label: "Pull request", url: PR(3) }] }], runs), [review("r1", "human-1", PR(3))]);
});

test("readWindow reads at most the cap, in turns, and defers the rest", () => {
  const q = ["a", "b", "c", "d"].map((id) => review(id, "human-1", PR(1)));
  const ids = (xs: ReadonlyArray<ReviewQuestion>) => xs.map((x) => x.runId).join("");
  const cases: ReadonlyArray<[number, number, string, string]> = [
    [10, 0, "abcd", ""], [4, 0, "abcd", ""], [2, 0, "ab", "cd"], [2, 1, "bc", "da"], [2, 3, "da", "bc"], [2, 4, "ab", "cd"], [2, 6, "cd", "ab"], [2, -1, "da", "bc"], [1, 2, "c", "dab"],
  ];
  for (const [cap, start, read, deferred] of cases) {
    const w = policy.readWindow([q[2]!, q[0]!, q[3]!, q[1]!], cap, start);
    assert.equal(ids(w.read), read, `cap ${cap} start ${start}`);
    assert.equal(ids(w.deferred), deferred, `cap ${cap} start ${start}`);
  }
  assert.deepEqual(policy.readWindow([], 3, 7), { read: [], deferred: [] });
  const names = policy.readWindow([review("a", "human-2", PR(1)), review("a", "human-1", PR(1))], 5, 0).read.map((x) => x.name);
  assert.deepEqual(names, ["human-1", "human-2"]);
});

test("syncWithdrawals: only merged or closed ends a wait", () => {
  const q = (n: number) => review(`r${n}`, "human-1", PR(n));
  const states: ReadonlyArray<[SyncState, boolean]> = [["merged", true], ["closed", true], ["open", false], ["unknown", false]];
  for (const [state, isWithdrawn] of states) assert.deepEqual(policy.syncWithdrawals([{ question: q(1), state }]), isWithdrawn ? [q(1)] : [], state);
  assert.deepEqual(policy.syncWithdrawals([]), []);
  const several = policy.syncWithdrawals([
    { question: q(1), state: "merged" }, { question: q(2), state: "open" }, { question: q(3), state: "closed" }, { question: q(4), state: "unknown" }, { question: q(5), state: "merged" },
  ]);
  assert.deepEqual(several, [q(1), q(3), q(5)]);
});

test("prSyncSettings: defaults, a valid value, a malformed one that takes the default and is named", () => {
  const defaults = { every: "5 minutes", maxReads: 20, rejected: [] };
  const cases: ReadonlyArray<[unknown, ReturnType<typeof watch.prSyncSettings>, string]> = [
    [undefined, defaults, "no config"], [null, defaults, "null"], ["text", defaults, "not an object"], [{}, defaults, "empty"],
    [{ prSyncEvery: null, prSyncMaxReads: null }, defaults, "nulls are absent"],
    [{ prSyncEvery: "10 minutes", prSyncMaxReads: 5 }, { every: "10 minutes", maxReads: 5, rejected: [] }, "both"],
    [{ prSyncEvery: "1 minute" }, { every: "1 minute", maxReads: 20, rejected: [] }, "one minute"],
    [{ prSyncEvery: "1 hour" }, { every: "1 hour", maxReads: 20, rejected: [] }, "one hour"],
    [{ prSyncEvery: "2 hours" }, { every: "2 hours", maxReads: 20, rejected: [] }, "two hours"],
    [{ prSyncEvery: "90 minutes" }, { every: "90 minutes", maxReads: 20, rejected: [] }, "90 minutes"],
    [{ prSyncEvery: " 7 Minutes " }, { every: "7 minutes", maxReads: 20, rejected: [] }, "normalised"],
    [{ prSyncEvery: "soon" }, { ...defaults, rejected: ["prSyncEvery"] }, "bad text"],
    [{ prSyncEvery: 5 }, { ...defaults, rejected: ["prSyncEvery"] }, "a number"],
    [{ prSyncEvery: "0 minutes" }, { ...defaults, rejected: ["prSyncEvery"] }, "zero"],
    [{ prSyncMaxReads: 0 }, { ...defaults, rejected: ["prSyncMaxReads"] }, "zero reads"],
    [{ prSyncMaxReads: -3 }, { ...defaults, rejected: ["prSyncMaxReads"] }, "negative reads"],
    [{ prSyncMaxReads: 1.5 }, { ...defaults, rejected: ["prSyncMaxReads"] }, "fractional reads"],
    [{ prSyncMaxReads: "9" }, { ...defaults, rejected: ["prSyncMaxReads"] }, "text reads"],
    [{ prSyncMaxReads: 1 }, { ...defaults, maxReads: 1 }, "one read"],
    [{ prSyncEvery: "x", prSyncMaxReads: "y" }, { ...defaults, rejected: ["prSyncEvery", "prSyncMaxReads"] }, "both bad"],
  ];
  for (const [raw, want, why] of cases) assert.deepEqual(watch.prSyncSettings(raw), want, why);
});

// ---------- the tick on the fake engine ----------

const CONFIG = "/fake/host/scene/config";
const SCHEMAS: PrSyncSchemas = { lines: {} as Sch<ReadonlyArray<string>> };
const AT = "2026-12-03T10:00:00.000Z";
const AT_MINUTES = Date.parse(AT) / 60000;

const viewOf = (url: string, state: PrState): ReadPrResult => ({
  kind: "read", pr: { url, state, isDraft: false, mergeability: "mergeable", mergeStatus: "clean", mergeCommit: null, reviews: [], comments: [] },
});
type Pr = PrState | "failed" | "not-found" | "throws";

type Scene = {
  readonly engine: ReturnType<typeof bareEngine>;
  t3: FakeT3Cli;
  readonly host: FakeHost;
  readonly reads: Array<{ project: string; url: string }>;
  readonly prs: Map<string, Pr>;
};

const t3q = (runId: string, name: string, url: string): T3Question => ({ runId, name, title: "review", choices: ["merge", "changes", "close"], links: link(url), commit: "abc", detail: "" });

const scene = (over: { alerts?: unknown; repos?: Record<string, unknown> | null; runs?: ReadonlyArray<RunInfo> } = {}): Scene => {
  const host = new FakeHost();
  if (over.alerts !== undefined) host.writeFile(`${CONFIG}/alerts.json`, JSON.stringify(over.alerts));
  if (over.repos !== null) for (const [repo, raw] of Object.entries(over.repos ?? { app: { project: "/repos/app" } })) host.writeFile(`${CONFIG}/repos/${repo}.json`, JSON.stringify(raw));
  const engine = bareEngine();
  engine.otherRuns.push(...(over.runs ?? [{ id: "r1", status: "waiting", tags: ["cf", "app", "T-1"] }, { id: "r2", status: "waiting", tags: ["cf", "app", "T-2"] }, { id: "r3", status: "running", tags: ["cf", "web", "T-3"] }]));
  return { engine, t3: new FakeT3Cli(), host, reads: [], prs: new Map() };
};

const tickOf = (s: Scene, now = AT) => createPrSyncTick({
  engine: s.engine.engine, schemas: SCHEMAS, policy, watch, host: s.host, t3cli: s.t3, configDir: CONFIG, now: () => new Date(now),
  github: {
    readPr: async (ref) => {
      s.reads.push({ project: ref.project, url: ref.url });
      const pr = s.prs.get(ref.url) ?? "open";
      if (pr === "throws") throw new Error("gh is gone");
      if (pr === "failed") return { kind: "failed", reason: "gh pr view failed (exit 1): rate limited" };
      if (pr === "not-found") return { kind: "not-found" };
      return viewOf(ref.url, pr);
    },
  },
});
const tick = (s: Scene, now = AT): Promise<RunOutcome> => s.engine.runWorkflow("sync-1", tickOf(s, now).body as () => Flow<unknown>, function* () {});
const has = (s: Scene, text: string): boolean => s.engine.logs.some((l) => l.includes(text));

test("a PR merged on GitHub: its review question is withdrawn, with a reason, and the tick reports it", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-3", PR(1))]);
  s.prs.set(PR(1), "merged");
  const out = await tick(s);
  assert.equal(out.status, "completed");
  assert.deepEqual(out.result, [`withdrawn human-3 of r1: ${PR(1)} is merged on GitHub`]);
  assert.deepEqual(s.t3.withdrawn, [{ runId: "r1", name: "human-3", reason: "PR is no longer open on GitHub (cf-pr-sync)" }]);
  assert.deepEqual(s.reads, [{ project: "/repos/app", url: PR(1) }]);
  assert.deepEqual(s.engine.stepNames(), ["sync:step"]);
  assert.ok(has(s, `cf-pr-sync: withdrawn human-3 of r1: ${PR(1)} is merged on GitHub`), s.engine.logs.join("\n"));
});

test("a PR closed on GitHub: withdrawn too", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  s.prs.set(PR(1), "closed");
  const out = await tick(s);
  assert.deepEqual(out.result, [`withdrawn human-1 of r1: ${PR(1)} is closed on GitHub`]);
  assert.equal(s.t3.withdrawn.length, 1);
});

test("an open PR: nothing is withdrawn, the branch is logged, and the tick ends skipped", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  const out = await tick(s);
  assert.deepEqual(out, { status: "skipped", reason: "nothing to sync", restarts: 0 });
  assert.deepEqual(s.t3.withdrawn, []);
  assert.ok(has(s, `cf-pr-sync: skipped open ${PR(1)} (r1 human-1)`), s.engine.logs.join("\n"));
});

test("a PR that cannot be read, or is not found, is never treated as merged or closed", async () => {
  for (const pr of ["failed", "not-found"] as const) {
    const s = scene();
    s.t3.asking([t3q("r1", "human-1", PR(1))]);
    s.prs.set(PR(1), pr);
    const out = await tick(s);
    assert.equal(out.status, "completed", pr);
    assert.deepEqual(s.t3.withdrawn, [], pr);
    assert.match(String((out.result as string[])[0]), new RegExp(`^read failed ${PR(1).replaceAll("/", "\\/")} \\(r1 human-1\\): .*; left alone$`), pr);
    assert.ok(has(s, "read failed"), pr);
  }
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  s.prs.set(PR(1), "failed");
  assert.match(String(((await tick(s)).result as string[])[0]), /rate limited/);
});

test("a read that throws ends the tick stopped and withdraws nothing", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1)), t3q("r2", "human-1", PR(2))]);
  s.prs.set(PR(1), "throws");
  s.prs.set(PR(2), "merged");
  const out = await tick(s);
  assert.equal(out.status, "stopped");
  assert.match(out.reason ?? "", /^cannot sync: gh is gone/);
  assert.deepEqual(s.t3.withdrawn, []);
});

test("several runs: only the merged and the closed one are withdrawn; the open and the unreadable are left", async () => {
  const s = scene({ runs: ["r1", "r2", "r3", "r4"].map((id, i) => ({ id, status: "waiting", tags: ["cf", i === 3 ? "web" : "app", `T-${i}`] })), repos: { app: { project: "/repos/app" }, web: { project: "/repos/web" } } });
  s.t3.asking(["r1", "r2", "r3", "r4"].map((id, i) => t3q(id, "human-1", PR(i + 1))));
  s.prs.set(PR(1), "merged");
  s.prs.set(PR(2), "open");
  s.prs.set(PR(3), "failed");
  s.prs.set(PR(4), "closed");
  const out = await tick(s);
  assert.deepEqual(s.t3.withdrawn.map((w) => w.runId), ["r1", "r4"]);
  assert.deepEqual(s.reads.map((r) => r.project), ["/repos/app", "/repos/app", "/repos/app", "/repos/web"]);
  assert.equal((out.result as string[]).length, 3);
});

test("questions that are not PR reviews, of ended runs or of other workflows are ignored: no read, no withdraw, skipped", async () => {
  const s = scene({ runs: [{ id: "r1", status: "waiting", tags: ["cf", "app", "T-1"] }, { id: "r2", status: "completed", tags: ["cf", "app", "T-2"] }] });
  s.t3.asking([
    t3q("r1", "spec-gate-1", PR(1)), { ...t3q("r1", "human-1", PR(1)), links: [] }, t3q("r2", "human-1", PR(2)), t3q("elsewhere", "human-1", PR(3)),
  ]);
  s.prs.set(PR(1), "merged");
  s.prs.set(PR(2), "merged");
  s.prs.set(PR(3), "merged");
  const out = await tick(s);
  assert.equal(out.status, "skipped");
  assert.deepEqual(s.reads, []);
  assert.deepEqual(s.t3.withdrawn, []);
});

test("a repo that is on hold or paused is still synced: the tick only ends waits", async () => {
  const s = scene();
  s.engine.store.set("cf/hold/app", { since: "2026-12-03T09:00:00.000Z", reason: "revert", pr: null, revertPr: null, runId: null });
  s.engine.store.set("cf/pause", { until: "2026-12-03T23:00:00.000Z", reason: "usage limit" });
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  s.prs.set(PR(1), "merged");
  await tick(s);
  assert.equal(s.t3.withdrawn.length, 1);
});

test("a withdraw the CLI refuses is reported and does not fail the tick", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  s.prs.set(PR(1), "merged");
  s.t3.withdrawQuestion = async () => ({ ok: false, reason: "exit 1: question is not open" });
  const out = await tick(s);
  assert.equal(out.status, "completed");
  assert.deepEqual(out.result, [`withdraw failed human-1 of r1 (${PR(1)} is merged): exit 1: question is not open`]);
});

test("the questions cannot be listed: reported, nothing read", async () => {
  const s = scene();
  s.t3.exiting("Error: down");
  const out = await tick(s);
  assert.equal(out.status, "completed");
  assert.match(String((out.result as string[])[0]), /^cannot list the open questions: exit 1: Error: down/);
  assert.deepEqual(s.reads, []);
});

test("the repo configs cannot be read: reported, nothing read", async () => {
  const s = scene({ repos: null });
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  const out = await tick(s);
  assert.match(String((out.result as string[])[0]), /^cannot read the repo configs: /);
  assert.deepEqual(s.reads, []);
});

test("a run whose repo config has no project is left alone and reported", async () => {
  for (const repos of [{ app: {} }, { other: { project: "/repos/other" } }, { app: { project: 3 } }]) {
    const s = scene({ repos });
    s.t3.asking([t3q("r1", "human-1", PR(1))]);
    s.prs.set(PR(1), "merged");
    const out = await tick(s);
    assert.match(String((out.result as string[])[0]), new RegExp(`^read failed ${PR(1).replaceAll("/", "\\/")} \\(r1 human-1\\): config/repos/app.json has no project; left alone$`));
    assert.deepEqual(s.t3.withdrawn, []);
    assert.deepEqual(s.reads, []);
  }
});

test("at most `prSyncMaxReads` PRs are read a tick, the rest are logged as deferred and read in turns", async () => {
  const runs = ["r1", "r2", "r3"].map((id) => ({ id, status: "waiting", tags: ["cf", "app", id] }));
  const seen = new Set<string>();
  for (const minute of [0, 1, 2]) {
    const s = scene({ alerts: { prSyncMaxReads: 2 }, runs });
    s.t3.asking(["r1", "r2", "r3"].map((id, i) => t3q(id, "human-1", PR(i + 1))));
    const out = await tick(s, new Date((AT_MINUTES - (AT_MINUTES % 3) + minute) * 60000).toISOString());
    assert.equal(s.reads.length, 2, `minute ${minute}`);
    const lines = out.status === "skipped" ? [] : (out.result as string[]);
    assert.equal(lines.filter((l) => l.startsWith("deferred ")).length, 1, `minute ${minute}`);
    assert.match(lines[0] ?? "", /: over 2 PR reads this tick$/);
    for (const r of s.reads) seen.add(r.url);
  }
  assert.equal(seen.size, 3, "every question is read within three ticks");
});

test("a malformed setting takes its default and is named in the report", async () => {
  const s = scene({ alerts: { prSyncMaxReads: 0, prSyncEvery: "soon" } });
  const out = await tick(s);
  assert.deepEqual(out.result, ["alerts.json prSyncEvery, prSyncMaxReads rejected; defaults in use"]);
});

test("a tick that crashes after the withdraw is replayed: the step runs again and the tick still ends", async () => {
  const s = scene();
  s.t3.asking([t3q("r1", "human-1", PR(1))]);
  s.prs.set(PR(1), "merged");
  const crash: CrashPoint = { at: "sync", when: "after-effect" };
  s.engine.crash = crash;
  const out = await tick(s);
  assert.equal(out.status, "completed");
  assert.equal(out.restarts, 1);
  assert.ok(s.t3.withdrawn.length >= 1);
});

// ---------- the whole chain: a cf@9 run waiting at human-1, a PR merged or closed on GitHub, one tick ----------

const REVIEWING = "cf/slots/app/reviewing";
const chain = async (end: "merged" | "closed" | "open") => {
  const t3 = new FakeT3Cli();
  let prUrl = "";
  const r = await runScenario({
    config: baseConfig, version: 9, asks: [[/^human-1$/, () => (t3.withdrawn.length === 0 ? BLOCK : null)]],
    setup: (w) => { w.github.polls = [{ state: end, changesRequested: null }]; },
    whileWaiting: async (world, engine, outcome) => {
      assert.equal(outcome.waitingOn, "human-1");
      assert.deepEqual(engine.store.get(REVIEWING), [RUN_ID]);
      prUrl = world.prs[0]!.url;
      world.prs[0]!.state = end === "open" ? "draft" : end;
      const s = scene({ runs: [{ id: RUN_ID, status: "waiting", tags: ["cf", "app", "T-0900"] }] });
      s.t3 = t3;
      s.t3.asking([t3q(RUN_ID, "human-1", prUrl)]);
      s.host.writeFile(`${CONFIG}/repos/app.json`, JSON.stringify({ project: "/repos/app" }));
      const sync = createPrSyncTick({
        engine: s.engine.engine, schemas: SCHEMAS, policy, watch, host: s.host, t3cli: t3, configDir: CONFIG, now: () => new Date(AT), github: world.github,
      });
      await s.engine.runWorkflow("sync-1", sync.body as () => Flow<unknown>, function* () {});
    },
  });
  return { r, t3, prUrl };
};

test("chain: a PR merged on GitHub while the run waits at human-1 ends the run `merged on GitHub` and frees its review slot", async () => {
  const { r, t3, prUrl } = await chain("merged");
  assert.deepEqual(t3.withdrawn.map((w) => [w.runId, w.name]), [[RUN_ID, "human-1"]]);
  assert.equal(r.outcome.status, "completed");
  assert.equal((r.outcome.result as { outcome: string; pr: string }).outcome, "merged on GitHub");
  assert.equal((r.outcome.result as { pr: string }).pr, prUrl);
  assert.deepEqual(r.engine.store.get(REVIEWING), []);
});

test("chain: a PR closed on GitHub while the run waits at human-1 stops the run `PR closed on GitHub` and frees its review slot", async () => {
  const { r, t3 } = await chain("closed");
  assert.equal(t3.withdrawn.length, 1);
  assert.equal(r.outcome.status, "stopped");
  assert.equal(r.outcome.reason, "PR closed on GitHub");
  assert.deepEqual(r.engine.store.get(REVIEWING), []);
});

test("chain: a PR still open leaves the run waiting at human-1 in the review slot", async () => {
  const { r, t3 } = await chain("open");
  assert.deepEqual(t3.withdrawn, []);
  assert.equal(r.outcome.status, "waiting");
  assert.equal(r.outcome.waitingOn, "human-1");
  assert.deepEqual(r.engine.store.get(REVIEWING), [RUN_ID]);
});
