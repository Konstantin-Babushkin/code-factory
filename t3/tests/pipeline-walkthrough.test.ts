// cf@10 (L83): a run that reaches the human review gate has a walkthrough page built before the ask, linked from it, rebuilt
// after a change round that pushed a new head, and never blocks or fails the run. Observed from outside: the step names, the
// ask's links, the log lines, what the agent and the renderer were given. cf@8 and cf@9 have none of it.
import assert from "node:assert/strict";
import { test } from "node:test";

import { answer, baseConfig, failedAgent, runScenario, yoloConfig, type ScenarioOptions, type ScenarioResult } from "./fakes/scenario.ts";

// The person merges at the first ask unless a scenario says otherwise (an ask nobody answered is not in the journal).
const merges: ScenarioOptions["asks"] = [[/^human-/, () => answer("merge")]];
const onCf10 = (opts: ScenarioOptions = {}): ReturnType<typeof runScenario> => runScenario({ version: 10, asks: merges, ...opts });
const names = (r: ScenarioResult): string[] => r.steps.map((s) => s.split(":")[0]);
const prNumber = (r: ScenarioResult): number => Number(r.world.prs[0].url.split("/").pop());
const askLinks = (r: ScenarioResult, name: string): unknown => r.engine.asked.find((a) => a.name === name)?.options.links;
const walkthroughLines = (r: ScenarioResult): string[] => r.engine.logs.filter((l) => l.startsWith("walkthrough:"));
const before = (steps: string[], first: string, second: string): boolean => steps.indexOf(first) !== -1 && steps.indexOf(first) < steps.indexOf(second);

test("cf@10 builds the page after the slot is released and before the first human ask, and the ask links it", async () => {
  const r = await onCf10();
  const steps = names(r);
  assert.deepEqual(steps.slice(steps.indexOf("slot-release-0"), steps.indexOf("human-1") + 1),
    ["slot-release-0", "walkthrough-check-1", "walkthrough-1", "walkthrough-render-1-1", "human-1"]);
  const n = prNumber(r);
  assert.deepEqual(askLinks(r, "human-1"), [
    { label: "Pull request", url: r.world.prs[0].url },
    { label: "Walkthrough", url: `http://localhost:7765/app/${n}.html` },
  ]);
  assert.deepEqual(r.world.walkthroughResets, [n]);
  assert.deepEqual(r.world.walkthroughRenders.map((x) => x.prNumber), [n]);
  assert.deepEqual(walkthroughLines(r), []);
});

test("the link is the served path when the container does not know the host port", async () => {
  const r = await onCf10({ setup: (w) => { w.walkthroughPort = null; } });
  assert.deepEqual(askLinks(r, "human-1"), [
    { label: "Pull request", url: r.world.prs[0].url }, { label: "Walkthrough", url: `/app/${prNumber(r)}.html` },
  ]);
});

test("the agent is the repo config's walkthrough model, else the implementer, in its own worktree, told where to write and what the skill is", async () => {
  const own = await onCf10({ config: { ...baseConfig, walkthrough: { instanceId: "codex", model: "gpt-x" } } });
  const call = own.engine.agentCalls.find((c) => c.name === "walkthrough-1");
  assert.deepEqual(call?.options.model, { instanceId: "codex", model: "gpt-x" });
  assert.equal(call?.options.workspace?.branch, "cf/T-0900-the-task--walkthrough-1");
  assert.equal(call?.options.workspace?.baseRef, "cf/T-0900-the-task");
  const n = prNumber(own);
  assert.match(call?.brief ?? "", new RegExp(`#${n} `));
  assert.ok(call?.brief.includes(`/repos/app/.pr-walkthroughs/${n}.json`), call?.brief);
  assert.ok(call?.brief.includes("/skills/pr-walkthrough/SKILL.md"), call?.brief);
  assert.ok(!call?.brief.includes("{{"), "every placeholder of the prompt is filled");
  const fallback = await onCf10();
  assert.deepEqual(fallback.engine.agentCalls.find((c) => c.name === "walkthrough-1")?.options.model, baseConfig.implementer);
});

test("render.py rejecting the data goes back to the same agent thread once, and the second try builds the page", async () => {
  const r = await onCf10({ setup: (w) => { w.renders = [{ ok: false, reason: "notes: no such path in the diff: a.ts" }]; } });
  assert.deepEqual(names(r).filter((s) => s.startsWith("walkthrough")),
    ["walkthrough-check-1", "walkthrough-1", "walkthrough-render-1-1", "walkthrough-1#2", "walkthrough-render-1-2"]);
  const first = r.engine.agentCalls.find((c) => c.name === "walkthrough-1");
  const second = r.engine.agentCalls.find((c) => c.name === "walkthrough-1#2");
  assert.equal(first?.options.thread, undefined);
  assert.ok(second?.options.thread !== undefined, "the second try continues the first one's thread");
  assert.ok(second?.brief.includes("notes: no such path in the diff: a.ts"), second?.brief);
  assert.equal((askLinks(r, "human-1") as unknown[]).length, 2);
  assert.deepEqual(walkthroughLines(r), []);
});

test("a long render failure reaches the agent as its last 2000 characters", async () => {
  const long = `${"x".repeat(5000)}FileNotFoundError: 7.json`;
  const r = await onCf10({ setup: (w) => { w.renders = [{ ok: false, reason: long }]; } });
  const retry = r.engine.agentCalls.find((c) => c.name === "walkthrough-1#2")?.brief ?? "";
  assert.ok(retry.includes("FileNotFoundError: 7.json") && !retry.includes("x".repeat(2001)), retry.length.toString());
});

test("two failed renders: the run still reaches human-1, without the link, with one log line naming the reason", async () => {
  const r = await onCf10({ setup: (w) => { w.renders = [{ ok: false, reason: "bad one" }, { ok: false, reason: "bad two" }]; } });
  assert.equal(r.outcome.status, "completed");
  const steps = names(r);
  assert.ok(before(steps, "walkthrough-skip-1", "human-1"));
  assert.deepEqual(askLinks(r, "human-1"), [{ label: "Pull request", url: r.world.prs[0].url }]);
  assert.deepEqual(walkthroughLines(r), [`walkthrough: T-0900 PR #${prNumber(r)}: skipped: 2 attempts failed, last: render.py rejected the page data: bad two`]);
});

test("an agent that fails twice is the same: no link, one log line, no question to a person", async () => {
  const r = await onCf10({ agents: [[/^walkthrough-1/, () => failedAgent("usage limit")]] });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(askLinks(r, "human-1"), [{ label: "Pull request", url: r.world.prs[0].url }]);
  assert.deepEqual(walkthroughLines(r), [`walkthrough: T-0900 PR #${prNumber(r)}: skipped: 2 attempts failed, last: the agent failed: usage limit`]);
  assert.ok(!names(r).some((s) => s.includes("/failed")), "a failed page agent asks nobody");
  assert.ok(!names(r).some((s) => s.includes("budget?")), "no budget or pause gate runs for a page");
});

test("a check that cannot run is a skipped page, not a failed run", async () => {
  const r = await onCf10({ setup: (w) => { w.walkthroughResetFailure = "disk full"; } });
  assert.equal(r.outcome.status, "completed");
  assert.deepEqual(askLinks(r, "human-1"), [{ label: "Pull request", url: r.world.prs[0].url }]);
  assert.equal(walkthroughLines(r).length, 1);
  assert.match(walkthroughLines(r)[0] ?? "", /skipped: the check failed: .*disk full/);
  assert.ok(!names(r).includes("walkthrough-1"));
});

test("a repo that does not gitignore the pages dir, or git cannot tell: no agent, one log line", async () => {
  for (const [isIgnored, why] of [[false, "does not gitignore"], [null, "could not tell"]] as const) {
    const r = await onCf10({ setup: (w) => { w.walkthroughIgnored = isIgnored; } });
    assert.equal(r.outcome.status, "completed");
    assert.deepEqual(names(r).filter((s) => s.startsWith("walkthrough")), ["walkthrough-check-1", "walkthrough-skip-1"]);
    assert.equal(walkthroughLines(r).length, 1);
    assert.ok(walkthroughLines(r)[0]?.includes(why), walkthroughLines(r)[0]);
    assert.deepEqual(r.world.walkthroughResets, []);
  }
});

test("a change round that pushed a new head rebuilds the page before the next ask, and the polls in between do not", async () => {
  const r = await onCf10({
    asks: [[/^human-/, (call) => (call === 0 ? null : call === 1 ? answer("changes", "again") : answer("merge"))]],
  });
  assert.equal(r.outcome.status, "completed");
  const steps = names(r);
  assert.deepEqual(steps.filter((s) => /^(walkthrough|human-|fix-human-\d+$)/.test(s)), [
    "walkthrough-check-1", "walkthrough-1", "walkthrough-render-1-1", "human-1", "human-2", "fix-human-2",
    "walkthrough-check-3", "walkthrough-3", "walkthrough-render-3-1", "human-3",
  ]);
  assert.ok(before(steps, "push-2", "walkthrough-check-3"));
  assert.equal(r.world.walkthroughRenders.length, 2);
  assert.equal(r.world.walkthroughResets.length, 2);
});

test("a rebuild that fails drops the old link: the next ask has the PR link only", async () => {
  const r = await onCf10({
    asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "again") : answer("merge"))]],
    setup: (w) => { w.renders = [{ ok: true }, { ok: false, reason: "x" }, { ok: false, reason: "y" }]; },
  });
  const links = r.engine.asked.filter((a) => a.name.startsWith("human-")).map((a) => (a.options.links ?? []).length);
  assert.deepEqual(links, [2, 1]);
  assert.equal(walkthroughLines(r).length, 1);
});

test("a YOLO run that merges has no page; one that stopped for a person gets one, however small", async () => {
  const merged = await onCf10({ config: yoloConfig });
  assert.ok(!names(merged).some((s) => s.startsWith("walkthrough")));
  const stopped = await onCf10({ config: yoloConfig, setup: (w) => { w.github.standings = [null]; } });
  assert.deepEqual(names(stopped).filter((s) => s.startsWith("walkthrough")), ["walkthrough-check-1", "walkthrough-1", "walkthrough-render-1-1"]);
  assert.equal((askLinks(stopped, "human-1") as unknown[]).length, 2);
});

test("cf@9 and cf@8 run no walkthrough step", async () => {
  for (const version of [8, 9]) {
    const r = await runScenario({ version });
    assert.ok(!names(r).some((s) => s.startsWith("walkthrough")), `cf@${version}`);
    assert.equal((askLinks(r, "human-1") as unknown[]).length, 1);
    assert.deepEqual(r.world.walkthroughRenders, []);
  }
});

test("a restart after the render step is journaled replays to the same ask without a second page, and after the render's effect re-runs only the render", async () => {
  const clean = await onCf10();
  const afterJournal = await onCf10({ crash: { at: "walkthrough-render-1-1", when: "after-journal" } });
  assert.deepEqual(names(afterJournal), names(clean));
  assert.equal(afterJournal.engine.restarts, 1);
  assert.equal(afterJournal.world.walkthroughRenders.length, 1);
  assert.equal(afterJournal.engine.agentCalls.filter((c) => c.name === "walkthrough-1").length, 1);
  const afterEffect = await onCf10({ crash: { at: "walkthrough-render-1-1", when: "after-effect" } });
  assert.deepEqual(names(afterEffect), names(clean));
  assert.equal(afterEffect.world.walkthroughRenders.length, 2);
  assert.equal(afterEffect.engine.agentCalls.filter((c) => c.name === "walkthrough-1").length, 1);
  assert.equal((askLinks(afterEffect, "human-1") as unknown[]).length, 2);
});

test("the brief carries cf's own verify result of the head the PR was pushed at, as proof", async () => {
  const r = await onCf10({ setup: (w) => { w.verifies = [{ ok: true, reason: "verify passed", head: "888bcbb1234567890", tail: "4300 tests passed" }]; } });
  const brief = r.engine.agentCalls.find((c) => c.name === "walkthrough-1")?.brief ?? "";
  assert.ok(!brief.includes("{{"), "every placeholder is filled");
  assert.ok(brief.includes("at commit `888bcbb1234567890`: passed at the PR head"), brief);
  assert.ok(brief.includes("4300 tests passed"), brief);
  assert.ok(brief.includes(baseConfig.verifyCommand), brief);
});

test("a verify result at another commit than the PR's head is marked not proof in the brief", async () => {
  const r = await onCf10({ setup: (w) => {
    w.verifies = [{ ok: true, reason: "verify passed", head: "888bcbb1234567890", tail: "stale tail" }];
    w.headOverride = "fffffff1234567890";
  } });
  const brief = r.engine.agentCalls.find((c) => c.name === "walkthrough-1")?.brief ?? "";
  assert.ok(brief.includes("passed at 888bcbb1234567890, not at the PR head; not proof"), brief);
  assert.ok(!brief.includes("passed at the PR head") && !brief.includes("stale tail"), brief);
});

test("a PR head git cannot tell is no proof either", async () => {
  const r = await onCf10({ setup: (w) => { w.headOverride = ""; } });
  const brief = r.engine.agentCalls.find((c) => c.name === "walkthrough-1")?.brief ?? "";
  assert.ok(brief.includes("not proof") && !brief.includes("passed at the PR head"), brief);
});

test("a rebuilt page after a change round gets the verify result of the new head, not the old one", async () => {
  const r = await onCf10({
    asks: [[/^human-/, (call) => (call === 0 ? answer("changes", "again") : answer("merge"))]],
    setup: (w) => { w.verifies = [
      { ok: true, reason: "verify passed", head: "1111111aaaa", tail: "first tail" },
      { ok: true, reason: "verify passed", head: "2222222bbbb", tail: "second tail" },
    ]; },
  });
  const briefs = r.engine.agentCalls.filter((c) => /^walkthrough-\d+$/.test(c.name)).map((c) => c.brief);
  assert.equal(briefs.length, 2);
  assert.ok(briefs[0]?.includes("1111111aaaa") && briefs[0].includes("first tail") && !briefs[0].includes("2222222bbbb"), briefs[0]);
  assert.ok(briefs[1]?.includes("2222222bbbb") && briefs[1].includes("second tail") && !briefs[1].includes("1111111aaaa"), briefs[1]);
});

test("cf@11 gives the same brief", async () => {
  const r = await runScenario({ version: 11, asks: merges, setup: (w) => { w.verifies = [{ ok: true, reason: "verify passed", head: "888bcbb1234567890", tail: "ok tail" }]; } });
  assert.ok((r.engine.agentCalls.find((c) => c.name === "walkthrough-1")?.brief ?? "").includes("passed at the PR head"));
});
