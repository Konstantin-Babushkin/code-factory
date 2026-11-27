// The I/O the cf@5 pipeline still does itself: git, gh and the configured shell commands through execFile, the
// prompt files. Moved out of cf.ts unchanged in behaviour (cf-ports task 3); cf-ports tasks 4 to 10 replace each
// group with a port, a fake and a contract. Plain promises, no T3 globals; pipeline.ts sees only the types
// GitOps / GitHubOps it declares. policy.ts comes in as an argument (a static import would be served from the
// T3 module cache after a change there); cf.ts imports this file dynamically with its mtime in the URL.
import { execFile } from "node:child_process";
import { existsSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import type * as PolicyModule from "./policy.ts";
import type { Check, GitHubOps, GitOps, Live, PrPoll, Pushed, Rebase } from "./pipeline.ts";

export type Out = { readonly code: number; readonly out: string };
export type Exec = (cmd: string, args: ReadonlyArray<string>, cwd: string, timeoutMin?: number) => Promise<Out>;

export const execFileOut: Exec = (cmd, args, cwd, timeoutMin = 45) =>
  new Promise<Out>((resolve) => {
    execFile(cmd, [...args], { cwd, maxBuffer: 64 * 1024 * 1024, timeout: timeoutMin * 60 * 1000 },
      (error, stdout, stderr) => {
        const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
        resolve({ code, out: `${stdout}${stderr}` });
      });
  });

export type RepoOpsConfig = {
  readonly policy: typeof PolicyModule;
  // The server's PATH, put back in front of every configured command (a login shell resets it).
  readonly serverPath: string | undefined;
  readonly exec?: Exec;
  readonly tempDir?: string;
  readonly now?: () => number;
};
export type RepoOps = { readonly git: GitOps; readonly github: GitHubOps };

const MERGE_STATE_READS = 6;
const MERGE_STATE_PAUSE_SECONDS = "10";

export const createRepoOps = (cfg: RepoOpsConfig): RepoOps => {
  const P = cfg.policy;
  const exec = cfg.exec ?? execFileOut;
  const tempDir = cfg.tempDir ?? tmpdir();
  const now = cfg.now ?? Date.now;
  const must = (what: string, o: Out): string => {
    if (o.code !== 0) throw new Error(`${what} failed: ${P.tail(o.out, 800)}`);
    return o.out;
  };
  const configured = (command: string, cwd: string, timeoutMin?: number) =>
    exec("sh", P.shellArgs(command, cfg.serverPath), cwd, timeoutMin);
  const lastUrl = (text: string): string => text.trim().split("\n").filter((l) => l.startsWith("http")).pop() ?? text.trim();
  const liveDir = (runId: string) => `${tempDir}/${P.liveDirName(runId)}`;

  const dropWorktree = async (project: string, dir: string): Promise<void> => {
    await exec("git", ["worktree", "remove", "--force", dir], project);
    rmSync(dir, { recursive: true, force: true });
    await exec("git", ["worktree", "prune"], project);
  };

  const rebase = async (worktree: string, baseRef: string): Promise<Rebase> => {
    must("fetch", await exec("git", ["fetch", "origin", baseRef], worktree));
    const onto = (await exec("git", ["rev-parse", `origin/${baseRef}`], worktree)).out.trim();
    const r = await exec("git", ["rebase", `origin/${baseRef}`], worktree);
    if (r.code === 0) return { ok: true, onto, detail: P.tail(r.out, 400) };
    const conflicts = (await exec("git", ["diff", "--name-only", "--diff-filter=U"], worktree)).out.trim();
    await exec("git", ["rebase", "--abort"], worktree);
    return { ok: false, onto, detail: conflicts || P.tail(r.out, 1500) };
  };

  const verify = async (worktree: string, baseRef: string, command: string): Promise<Check> => {
    const head = (await exec("git", ["rev-parse", "HEAD"], worktree)).out.trim();
    const dirty = await exec("git", ["status", "--porcelain"], worktree);
    if (dirty.code !== 0) return { ok: false, reason: "not a git worktree", head, tail: P.tail(dirty.out) };
    if (dirty.out.trim() !== "") return { ok: false, reason: "uncommitted changes", head, tail: P.tail(dirty.out) };
    const ahead = await exec("git", ["rev-list", "--count", `origin/${baseRef}..HEAD`], worktree);
    if (ahead.out.trim() === "0") return { ok: false, reason: "no commits on the branch", head, tail: "" };
    const v = await configured(command, worktree);
    return { ok: v.code === 0, reason: v.code === 0 ? "verify passed" : `verify exit ${v.code}`, head, tail: P.tail(v.out) };
  };

  const e2e = async (worktree: string, command: string | null): Promise<Check> => {
    const head = (await exec("git", ["rev-parse", "HEAD"], worktree)).out.trim();
    const v = await configured(command ?? "true", worktree, 60);
    return { ok: v.code === 0, reason: v.code === 0 ? "e2e passed" : `e2e exit ${v.code}`, head, tail: P.tail(v.out) };
  };

  const push = async (worktree: string, branch: string): Promise<Pushed> => {
    const out = must("push", await exec("git", ["push", "--force-with-lease", "-u", "origin", `HEAD:${branch}`], worktree));
    return { at: new Date(now()).toISOString(), log: P.tail(out, 400) };
  };

  // The post-merge command in a fresh detached worktree of origin/<base>. Safe to run twice: the directory is
  // derived from the run id and removed first (the command's own deploy may reload T3, which interrupts the
  // step and runs it again).
  const live = async (a: { project: string; baseRef: string; runId: string; command: string; timeoutMinutes: number }): Promise<Live> => {
    const dir = liveDir(a.runId);
    await dropWorktree(a.project, dir);
    must("fetch", await exec("git", ["fetch", "origin", a.baseRef], a.project));
    must("worktree add", await exec("git", ["worktree", "add", "--detach", dir, `origin/${a.baseRef}`], a.project));
    const head = (await exec("git", ["rev-parse", "HEAD"], dir)).out.trim();
    const v = await configured(a.command, dir, a.timeoutMinutes);
    await dropWorktree(a.project, dir);
    return { ok: v.code === 0, head, tail: P.liveTail(v.out) };
  };

  const prNumber = (url: string): string => url.split("/").pop() ?? "";
  const field = async (project: string, prUrl: string, name: string, jq: string = name): Promise<string> =>
    (await exec("gh", ["pr", "view", prUrl, "--json", name, "-q", `.${jq}`], project)).out.trim();
  const existingPr = async (cwd: string, branch: string): Promise<string | null> => {
    const o = await exec("gh", ["pr", "view", branch, "--json", "url", "-q", ".url"], cwd);
    return o.code === 0 && o.out.trim().startsWith("http") ? o.out.trim() : null;
  };

  // A revert PR when `pullRequests.act(pr, "revert")` is not available: `git revert` of the merge commit on
  // cf/<id>-revert, then a ready (not draft) PR. A re-run finds the PR it made.
  const revertByGit = async (a: { project: string; baseRef: string; runId: string; prUrl: string; id: string; title: string }): Promise<string> => {
    const branch = `cf/${a.id}-revert`;
    const existing = await existingPr(a.project, branch);
    if (existing !== null) return existing;
    const sha = await field(a.project, a.prUrl, "mergeCommit", "mergeCommit.oid");
    if (!P.isSha(sha)) throw new Error("revert: the PR has no merge commit");
    const dir = `${liveDir(a.runId)}-revert`;
    await dropWorktree(a.project, dir);
    must("fetch", await exec("git", ["fetch", "origin", a.baseRef], a.project));
    must("worktree add", await exec("git", ["worktree", "add", "-B", branch, dir, `origin/${a.baseRef}`], a.project));
    const parents = (await exec("git", ["rev-list", "--parents", "-n", "1", sha], dir)).out.trim().split(/\s+/).length - 1;
    must("git revert", await exec("git", [...P.revertArgs(sha, parents)], dir));
    must("push", await exec("git", ["push", "--force-with-lease", "-u", "origin", `HEAD:${branch}`], dir));
    const made = must("gh pr create", await exec("gh", ["pr", "create", "--base", a.baseRef, "--head", branch,
      "--title", `Revert ${a.id}: ${a.title}`, "--body", `Reverts ${a.prUrl} (code-factory live test failed after the merge).`], dir));
    await dropWorktree(a.project, dir);
    await exec("git", ["branch", "-D", branch], a.project);
    return lastUrl(made);
  };

  // Slots are released by the pipeline; here the run's worktrees and branches go: the live-test directories
  // always, then every worktree and branch under `branchPrefix`.
  const cleanup = async (a: { project: string; runId: string; branchPrefix: string | null }): Promise<void> => {
    for (const dir of [liveDir(a.runId), `${liveDir(a.runId)}-revert`]) {
      if (existsSync(dir)) await dropWorktree(a.project, dir);
    }
    const prefix = a.branchPrefix;
    if (prefix === null) return;
    const list = (await exec("git", ["worktree", "list", "--porcelain"], a.project)).out;
    for (const block of list.split("\n\n")) {
      const path = /^worktree (.+)$/m.exec(block)?.[1];
      const ref = /^branch (.+)$/m.exec(block)?.[1];
      if (path && ref?.startsWith(prefix)) await exec("git", ["worktree", "remove", "--force", path], a.project);
    }
    await exec("git", ["worktree", "prune"], a.project);
    const branches = (await exec("git", ["for-each-ref", "--format=%(refname:short)", `${prefix}*`], a.project)).out;
    for (const b of branches.split("\n").filter(Boolean)) await exec("git", ["branch", "-D", b], a.project);
  };

  const feedback = async (project: string, prUrl: string): Promise<string> => {
    const conv = await exec("gh", ["pr", "view", prUrl, "--comments"], project);
    const inline = await exec("gh", ["api", `repos/{owner}/{repo}/pulls/${prNumber(prUrl)}/comments`,
      "--jq", '.[] | "\\(.path):\\(.line // .original_line) \\(.user.login): \\(.body)"'], project);
    return P.tail(`${conv.out}\n--- inline ---\n${inline.out}`, 6000);
  };

  // PR state plus the newest "changes requested" review submitted after `since`, if any.
  const poll = async (project: string, prUrl: string, since: string): Promise<PrPoll> => {
    const o = await exec("gh", ["pr", "view", prUrl, "--json", "state,reviews"], project);
    if (o.code !== 0) return { state: "unknown", changesRequested: null };
    const d = JSON.parse(o.out) as { state: string; reviews: ReadonlyArray<PolicyModule.PrReview> };
    return { state: d.state.toLowerCase(), changesRequested: P.changesRequestedSince(d.reviews, since) };
  };

  // Names and links of the PR's checks that are not green, for the implementer's fix brief.
  const failingChecks = async (project: string, prUrl: string): Promise<string> => {
    const o = await exec("gh", ["pr", "checks", prUrl, "--json", "name,state,link"], project);
    return o.out.trim() === "" ? "(gh pr checks gave no output)" : P.tail(o.out, 4000);
  };

  // GitHub computes mergeability lazily: read until `mergeable` is known and return the last read.
  const mergeState = async (project: string, prUrl: string): Promise<string> => {
    let last = "";
    for (let i = 0; i < MERGE_STATE_READS; i++) {
      if (i > 0) await exec("sleep", [MERGE_STATE_PAUSE_SECONDS], project);
      last = (await exec("gh", ["pr", "view", prUrl, "--json", "mergeable,mergeStateStatus,state"], project)).out.trim();
      if (!/"mergeable"\s*:\s*"UNKNOWN"/i.test(last)) return last;
    }
    return last;
  };

  // GitHub creates the revert PR asynchronously: look a few times for the open one that reverts `prUrl`.
  const findRevertPr = async (project: string, prUrl: string, prTitle: string): Promise<string | null> => {
    for (let i = 0; i < MERGE_STATE_READS; i++) {
      if (i > 0) await exec("sleep", [MERGE_STATE_PAUSE_SECONDS], project);
      const o = await exec("gh", ["pr", "list", "--state", "open", "--search", "Revert in:title", "--limit", "30",
        "--json", "url,title,body"], project);
      const url = o.code === 0 ? P.pickRevertPr(o.out, prNumber(prUrl), prTitle) : null;
      if (url !== null) return url;
    }
    return null;
  };

  const createDraftPr = async (a: { cwd: string; base: string; head: string; title: string; body: string }): Promise<string> =>
    lastUrl(must("gh pr create", await exec("gh", ["pr", "create", "--draft", "--base", a.base, "--head", a.head,
      "--title", a.title, "--body", a.body], a.cwd)));

  return {
    git: { rebase, verify, e2e, push, live, revertByGit, cleanup },
    github: { feedback, poll, failingChecks, field, mergeState, findRevertPr, existingPr, createDraftPr },
  };
};

// ---------- files next to the workflow (prompts, example config) ----------

export const PROMPTS_DIR = fileURLToPath(new URL("../prompts/", import.meta.url));

export const loadPrompts = (dir: string = PROMPTS_DIR): Record<string, string> => {
  const out: Record<string, string> = {};
  for (const f of readdirSync(dir)) if (f.endsWith(".md")) out[f.slice(0, -3)] = readFileSync(dir + f, "utf8");
  return out;
};

export const loadRepoConfigs = (dir: string): ReadonlyArray<{ repo: string; raw: Record<string, unknown> }> =>
  readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => ({
    repo: f.slice(0, -5),
    raw: JSON.parse(readFileSync(`${dir}/${f}`, "utf8")) as Record<string, unknown>,
  }));

export const EXAMPLE_REPOS_DIR = fileURLToPath(new URL("../config.example/repos/", import.meta.url));
