// The live GitHub scene's sequence, run over a stand-in `gh` that keeps a repo's PRs in memory (the live run itself is
// `make contract.live`, which opens real PRs on code-factory-smoke): the scene reads each step back through the real
// GitHub port, leaves the base branch clean, fails with what was wrong, and cleans up a failed attempt.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createGitHub, type GhRun, type GhRunner } from "../workflows/lib/ports/github.ts";
import { roundTrip } from "./live/github-round-trip.ts";
import type { PrActs } from "./live/pr-effects-probe.ts";
import { bareEngine, Fx, NO_SCHEMAS } from "./fakes/engine.ts";

type Pr = { url: string; head: string; title: string; state: "OPEN" | "MERGED" | "CLOSED"; isDraft: boolean; comments: string[]; mergeCommit: string | null };

const SLUG = "acme/smoke";
const out = (stdout: string): GhRun => ({ code: 0, stdout, stderr: "" });
const err = (stderr: string): GhRun => ({ code: 1, stdout: "", stderr });

// `files` are the files on the base branch; a file put on a branch reaches it only when that branch's PR merges.
type Hub = { gh: GhRunner; prs: Pr[]; calls: string[]; files: Set<string>; onBranch: Map<string, string[]>; branches: Set<string>; failOn?: string };

const hub = (): Hub => {
  const h: Hub = { prs: [], calls: [], files: new Set(), onBranch: new Map(), branches: new Set(), gh: async () => err("unset") };
  const find = (ref: string): Pr | undefined => h.prs.find((p) => p.url === ref || p.head === ref);
  const view = (p: Pr) => JSON.stringify({
    state: p.state, isDraft: p.isDraft, mergeable: "MERGEABLE", mergeStateStatus: "CLEAN", url: p.url, reviews: [],
    mergeCommit: p.mergeCommit === null ? null : { oid: p.mergeCommit },
    comments: p.comments.map((body) => ({ author: { login: "bot" }, body, createdAt: "2026-11-27T08:00:00Z" })),
  });
  h.gh = async (args) => {
    const line = args.join(" ");
    h.calls.push(line);
    if (h.failOn !== undefined && line.includes(h.failOn)) return err(`injected failure on ${h.failOn}`);
    const [a, b, c = ""] = args;
    if (a === "repo") return out(`${SLUG}\n`);
    if (a === "api") {
      if (b.includes("/git/ref/heads/")) return out("a".repeat(40));
      if (b.endsWith("/git/refs")) { h.branches.add(args.find((x) => x.startsWith("ref="))!.slice(15)); return out("{}"); }
      if (b.includes("/contents/")) {
        const file = b.slice(b.indexOf("/contents/") + 10).split("?")[0]!;
        if (args.includes("PUT")) { const branch = args.find((x) => x.startsWith("branch="))!.slice(7); h.onBranch.set(branch, [...(h.onBranch.get(branch) ?? []), file]); return out("{}"); }
        return h.files.has(file) ? out("{}") : err("HTTP 404");
      }
      if (b === "-X") { h.branches.delete(args[3]!.split("/heads/")[1]!); return out(""); }
      if (args.some((x) => x.includes("/comments"))) return out("[[]]");
    }
    if (a === "pr" && b === "create") {
      const url = `https://github.com/${SLUG}/pull/${h.prs.length + 1}`;
      const title = args[args.indexOf("--title") + 1]!;
      h.prs.push({ url, head: args[args.indexOf("--head") + 1]!, title, state: "OPEN", isDraft: args.includes("--draft"), comments: [], mergeCommit: null });
      return out(`${url}\n`);
    }
    const pr = find(c);
    if (a === "pr" && b === "view") return pr ? (args.includes("--json") && args[args.indexOf("--json") + 1] === "url" ? out(JSON.stringify({ url: pr.url })) : out(view(pr))) : err("no pull requests found for branch");
    if (a === "pr" && b === "checks") return err("no checks reported on the 'x' branch");
    if (a === "pr" && pr !== undefined) {
      if (b === "ready") pr.isDraft = false;
      else if (b === "comment") pr.comments.push(args[args.indexOf("--body") + 1]!);
      else if (b === "merge") {
        pr.state = "MERGED";
        pr.mergeCommit = String(h.prs.indexOf(pr) + 1).padStart(40, "b");
        for (const f of h.onBranch.get(pr.head) ?? []) h.files.add(f);
        if (pr.title.startsWith("Revert")) h.files.clear();
      } else if (b === "close" && pr.state === "OPEN") pr.state = "CLOSED";
      return out("");
    }
    return err(`unexpected gh ${line}`);
  };
  return h;
};

// T3.pullRequests.act and wait stand-in: what GitHub would show after them, through the hub's own gh commands, and a record of the calls.
const prActs = (h: Hub, calls: string[], standing: { state: string; checks: string } = { state: "merged", checks: "none" }): PrActs => {
  const through = async (what: string, args: ReadonlyArray<string>): Promise<void> => {
    const run = await h.gh(args, "/factory/repos/smoke");
    if (run.code !== 0) throw new Error(`T3.pullRequests.${what} on the real T3 runtime: ${run.stderr}`);
  };
  return {
    ready: async (url) => { calls.push(`ready ${url}`); await through("act (ready)", ["pr", "ready", url, "-R", SLUG]); },
    merge: async (url, method) => { calls.push(`merge ${url} ${method}`); await through("act (merge)", ["pr", "merge", url, "-R", SLUG, `--${method}`]); },
    refusedMerge: async (url, method) => { calls.push(`refused-merge ${url} ${method}`); return "Pull request is already merged"; },
    checks: async (url) => { calls.push(`checks ${url}`); return standing; },
  };
};

const scene = (h: Hub, opts: { failRevertCalls?: number; standing?: { state: string; checks: string } } = {}) => {
  let revertCalls = 0;
  const probeCalls: string[] = [];
  const logs: string[] = [];
  const unreachable = (): never => { throw new Error("T3.pullRequests is reachable only inside a workflow run"); };
  const github = createGitHub({
    policy, gh: h.gh, engine: bareEngine().engine, schemas: NO_SCHEMAS, pause: async () => {},
    effects: { act: () => new Fx(async () => unreachable()), waitForChecks: () => new Fx(async () => unreachable()) },
  });
  const trip = roundTrip({
    gh: h.gh, github, pr: prActs(h, probeCalls, opts.standing), project: "/factory/repos/smoke", baseRef: "main", stamp: () => "20261127T080000", log: (l) => logs.push(l),
    revert: async (a) => {
      if (++revertCalls <= (opts.failRevertCalls ?? 0)) throw new Error("revert PR could not be opened");
      const made = await github.createPr({ cwd: a.project, base: a.baseRef, head: `cf/${a.id}-revert`, title: `Revert ${a.id}: ${a.title}`, body: `Reverts ${a.prUrl}`, isDraft: false });
      if (made.kind !== "created") throw new Error(made.reason);
      return made.url;
    },
  });
  return { trip, logs, probeCalls };
};

test("a whole round trip leaves the base branch as it was: both PRs merged, the file gone, nothing open", async () => {
  const h = hub();
  const { trip, logs } = scene(h);
  await trip.run();
  assert.deepEqual(h.prs.map((p) => p.state), ["MERGED", "MERGED"]);
  assert.equal(h.prs[0]!.isDraft, false, "the PR was marked ready before it merged");
  assert.deepEqual([...h.files], [], "the revert removed the file");
  assert.ok(logs.some((l) => /revert PR/.test(l)));
});

test("ready, merge, the checks wait and a refused second merge of the first PR go through T3.pullRequests in that order, and gh does not do them", async () => {
  const h = hub();
  const { trip, probeCalls } = scene(h);
  await trip.run();
  const url = "https://github.com/acme/smoke/pull/1";
  assert.deepEqual(probeCalls, [`ready ${url}`, `merge ${url} squash`, `checks ${url}`, `refused-merge ${url} squash`]);
  assert.deepEqual(h.calls.filter((c) => c.startsWith("pr ready") || c.startsWith("pr merge")).map((c) => c.split(" ").slice(0, 3).join(" ")), [
    "pr ready https://github.com/acme/smoke/pull/1", "pr merge https://github.com/acme/smoke/pull/1", "pr merge https://github.com/acme/smoke/pull/2",
  ], "the hub saw the probe's ready and merge, and gh merged only the revert PR itself");
});

test("a merged PR that T3 does not stand merged with no checks fails the scene with what T3 said, and cleanup then reverts what merged", async () => {
  const h = hub();
  const { trip, probeCalls } = scene(h, { standing: { state: "open", checks: "pending" } });
  await assert.rejects(trip.run(), /T3 stands a merged PR without CI merged with no checks: \{"state":"open","checks":"pending"\}/);
  assert.deepEqual(probeCalls.map((c) => c.split(" ")[0]), ["ready", "merge", "checks"]);
  await trip.cleanup();
  assert.deepEqual(h.prs.map((p) => p.state), ["MERGED", "MERGED"]);
  assert.deepEqual([...h.files], []);
});

test("the first PR's branch is deleted after T3 merged it, since T3's merge does not delete it", async () => {
  const h = hub();
  const { trip } = scene(h);
  await trip.run();
  assert.ok(h.calls.some((c) => c.startsWith("api -X DELETE repos/acme/smoke/git/refs/heads/contract-live/")), h.calls.join("\n"));
});

test("the PR is a draft when created, and is read back as one by the port", async () => {
  const h = hub();
  const { trip } = scene(h);
  await trip.run();
  assert.ok(h.calls.some((c) => c.startsWith("pr create --draft")), h.calls.join("\n"));
});

test("a PR that GitHub shows as not a draft after `ready`... fails the scene with what it saw", async () => {
  const h = hub();
  const original = h.gh;
  h.gh = async (args, cwd) => (args[0] === "pr" && args[1] === "ready" ? out("") : original(args, cwd));
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /a PR marked ready is open and not a draft/);
});

test("a failing step names the command that failed, and cleanup closes the open PR and deletes the branch", async () => {
  const h = hub();
  h.failOn = "pr merge";
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /T3\.pullRequests\.act \(merge\) on the real T3 runtime: injected failure/);
  h.failOn = undefined;
  await trip.cleanup();
  assert.deepEqual(h.prs.map((p) => p.state), ["CLOSED"]);
  assert.deepEqual([...h.branches], []);
});

test("a file left on the base branch after the revert fails the scene", async () => {
  const h = hub();
  const original = h.gh;
  h.gh = async (args, cwd) => {
    const run = await original(args, cwd);
    if (args[0] === "pr" && args[1] === "merge" && h.prs.filter((p) => p.state === "MERGED").length === 2) h.files.add("contract/20261127T080000.txt");
    return run;
  };
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /does not hold the file/);
});

test("cleanup before anything ran does nothing", async () => {
  const h = hub();
  await scene(h).trip.cleanup();
  assert.deepEqual(h.calls, []);
});

test("a revert merge that fails after the first PR merged is finished by cleanup: the base branch loses the file", async () => {
  const h = hub();
  h.failOn = "pr merge https://github.com/acme/smoke/pull/2";
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /merge revert: gh pr merge/);
  assert.deepEqual([...h.files], ["contract/20261127T080000.txt"], "the first PR's file is on the base branch after the failed attempt");
  h.failOn = undefined;
  await trip.cleanup();
  assert.deepEqual(h.prs.map((p) => p.state), ["MERGED", "MERGED"]);
  assert.deepEqual([...h.files], []);
  assert.deepEqual([...h.branches], []);
});

test("a revert PR that could not be opened is opened by cleanup, once, and merged", async () => {
  const h = hub();
  const { trip, logs } = scene(h, { failRevertCalls: 1 });
  await assert.rejects(trip.run(), /revert PR could not be opened/);
  assert.equal(h.prs.length, 1);
  await trip.cleanup();
  assert.deepEqual(h.prs.map((p) => p.state), ["MERGED", "MERGED"]);
  assert.deepEqual([...h.files], []);
  assert.ok(logs.some((l) => /cleanup reverted contract\/20261127T080000\.txt/.test(l)), logs.join("\n"));
});

test("when the revert cannot be finished either, cleanup still closes what is open and then fails with the reason", async () => {
  const h = hub();
  h.failOn = "pr merge https://github.com/acme/smoke/pull/2";
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /merge revert/);
  await assert.rejects(trip.cleanup(), /merge revert: gh pr merge .* injected failure/);
  assert.equal(h.prs[1]!.state, "CLOSED", "the revert PR is closed rather than left open");
  assert.deepEqual([...h.branches], []);
});

test("cleanup of an attempt whose merge never landed does not revert anything", async () => {
  const h = hub();
  h.failOn = "pr merge";
  const { trip } = scene(h);
  await assert.rejects(trip.run(), /T3\.pullRequests\.act \(merge\) on the real T3 runtime/);
  h.failOn = undefined;
  await trip.cleanup();
  assert.equal(h.prs.length, 1);
  assert.deepEqual(h.prs.map((p) => p.state), ["CLOSED"]);
});
