// The I/O the cf@5 pipeline still does itself: gh through execFile; git goes through the git port (ports/git.ts) and the
// configured shell commands through the shell port (ports/shell.ts). The
// prompt files. Moved out of cf.ts unchanged in behaviour (cf-ports task 3); cf-ports tasks 4 to 10 replace each
// group with a port, a fake and a contract. Plain promises, no T3 globals; pipeline.ts sees only the types
// GitOps / GitHubOps it declares. policy.ts comes in as an argument (a static import would be served from the
// T3 module cache after a change there); cf.ts imports this file dynamically with its mtime in the URL.
import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import type { GitPort, GitStep } from "./ports/git.ts";
import type * as PolicyModule from "./policy.ts";
import type { Check, GitHubOps, GitOps, Live, PrPoll, Pushed, RedCheck, Rebase } from "./pipeline.ts";
import type { ShellPort } from "./ports/shell.ts";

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
  readonly shell: ShellPort;
  readonly git: GitPort;
  readonly exec?: Exec;
  readonly tempDir?: string;
  readonly now?: () => number;
};
export type RepoOps = { readonly git: GitOps; readonly github: GitHubOps };

const VERIFY_TIMEOUT_MINUTES = 45;
const E2E_TIMEOUT_MINUTES = 60;
const RED_TEST_TIMEOUT_MINUTES = 10;
// Directories whose npm dependencies the red check's tests may import.
const NODE_PROJECT_DIRS: ReadonlyArray<string> = [".", "t3"];
const MERGE_STATE_READS = 6;
const MERGE_STATE_PAUSE_SECONDS = "10";

export const createRepoOps = (cfg: RepoOpsConfig): RepoOps => {
  const P = cfg.policy;
  const git = cfg.git;
  const exec = cfg.exec ?? execFileOut;
  const tempDir = cfg.tempDir ?? tmpdir();
  const now = cfg.now ?? Date.now;
  const must = (what: string, o: Out): string => {
    if (o.code !== 0) throw new Error(`${what} failed: ${P.tail(o.out, 800)}`);
    return o.out;
  };
  const mustStep = (what: string, s: GitStep): void => {
    if (!s.ok) throw new Error(`${what} failed: ${P.tail(s.reason, 800)}`);
  };
  const lastUrl = (text: string): string => text.trim().split("\n").filter((l) => l.startsWith("http")).pop() ?? text.trim();
  const liveDir = (runId: string) => `${tempDir}/${P.liveDirName(runId)}`;
  const redDir = (runId: string) => `${tempDir}/${P.redDirName(runId)}`;

  const dropWorktree = async (project: string, dir: string): Promise<void> => {
    await git.removeWorktree(project, dir);
    rmSync(dir, { recursive: true, force: true });
    await git.pruneWorktrees(project);
  };

  const rebase = async (worktree: string, baseRef: string): Promise<Rebase> => {
    mustStep("fetch", await git.fetchBase(worktree, baseRef));
    const r = await git.rebaseOnto(worktree, baseRef);
    if (r.status === "ok") return { ok: true, onto: r.onto, detail: P.tail(r.output, 400) };
    return { ok: false, onto: r.onto, detail: r.status === "conflict" ? r.files.join("\n") : P.tail(r.reason, 1500) };
  };

  const verify = async (worktree: string, baseRef: string, command: string): Promise<Check> => {
    const head = (await git.resolveRef(worktree, "HEAD")) ?? "";
    const tree = await git.workingTree(worktree);
    if (tree.status === "not-a-worktree") return { ok: false, reason: "not a git worktree", head, tail: P.tail(tree.reason) };
    if (tree.status === "dirty") return { ok: false, reason: "uncommitted changes", head, tail: P.tail(tree.changes) };
    if ((await git.commitsAhead(worktree, `origin/${baseRef}`)) === 0) return { ok: false, reason: "no commits on the branch", head, tail: "" };
    const v = await cfg.shell.runConfigured(command, { cwd: worktree, timeoutMinutes: VERIFY_TIMEOUT_MINUTES });
    return { ...P.describeRun("verify", v), head };
  };

  const e2e = async (worktree: string, command: string | null): Promise<Check> => {
    const head = (await git.resolveRef(worktree, "HEAD")) ?? "";
    const v = await cfg.shell.runConfigured(command ?? "true", { cwd: worktree, timeoutMinutes: E2E_TIMEOUT_MINUTES });
    return { ...P.describeRun("e2e", v), head };
  };

  const push = async (worktree: string, branch: string): Promise<Pushed> => {
    const pushed = await git.pushWithLease(worktree, branch);
    if (pushed.status !== "pushed") throw new Error(`push failed: ${P.tail(pushed.reason, 800)}`);
    return { at: new Date(now()).toISOString(), log: P.tail(pushed.output, 400) };
  };

  // The post-merge command in a fresh detached worktree of origin/<base>. Safe to run twice: the directory is
  // derived from the run id and removed first (the command's own deploy may reload T3, which interrupts the
  // step and runs it again).
  const live = async (a: { project: string; baseRef: string; runId: string; command: string; timeoutMinutes: number }): Promise<Live> => {
    const dir = liveDir(a.runId);
    await dropWorktree(a.project, dir);
    mustStep("fetch", await git.fetchBase(a.project, a.baseRef));
    mustStep("worktree add", await git.addWorktree({ project: a.project, dir, baseRef: a.baseRef, branch: null }));
    const head = (await git.resolveRef(dir, "HEAD")) ?? "";
    const v = await cfg.shell.runConfigured(a.command, { cwd: dir, timeoutMinutes: a.timeoutMinutes });
    await dropWorktree(a.project, dir);
    return { ok: "ok" in v, head, tail: v.tail };
  };

  // cf@6 red check. The branch's added and changed test files (committed content, verify proved the tree clean)
  // are copied into a fresh detached worktree of origin/<base> and run there one by one. Safe to run twice: the
  // directory comes from the run id and is removed first and last.
  const redCheck = async (a: { worktree: string; project: string; baseRef: string; runId: string; testCommand: string | null }): Promise<RedCheck> => {
    const changed = await git.changedFiles(a.worktree, `origin/${a.baseRef}`);
    if (!changed.ok) throw new Error(`changed files failed: ${P.tail(changed.reason, 800)}`);
    const tests = changed.files.filter((f) => f.status !== "deleted" && P.isTestFile(f.path));
    if (tests.length === 0) return { files: [] };
    const dir = redDir(a.runId);
    await dropWorktree(a.project, dir);
    try {
      mustStep("fetch", await git.fetchBase(a.project, a.baseRef));
      mustStep("worktree add", await git.addWorktree({ project: a.project, dir, baseRef: a.baseRef, branch: null }));
      await linkNodeModules(a.worktree, dir, a.baseRef);
      for (const t of tests) {
        const shown = await git.showFile(a.worktree, "HEAD", t.path);
        if (!shown.ok) throw new Error(`read ${t.path} failed: ${P.tail(shown.reason, 800)}`);
        mkdirSync(dirname(`${dir}/${t.path}`), { recursive: true });
        writeFileSync(`${dir}/${t.path}`, shown.text);
      }
      const files: PolicyModule.RedCheckFile[] = [];
      for (const t of tests) {
        const command = P.testRunCommand(t.path, a.testCommand);
        const isNew = t.status === "added";
        if (command === null) {
          files.push({ path: t.path, isNew, outcome: "unrunnable" });
          continue;
        }
        const run = await cfg.shell.runConfigured(command, { cwd: dir, timeoutMinutes: RED_TEST_TIMEOUT_MINUTES });
        files.push({ path: t.path, isNew, outcome: P.classifyBaseRun(run) });
      }
      return { files };
    } finally {
      await dropWorktree(a.project, dir);
    }
  };

  // The base worktree has no node_modules (untracked), so a test importing an npm dev dependency could not load.
  // The branch's install is shared only when both sides pin the same lockfile; else the package stays missing and
  // classifyBaseRun reports it as not red.
  const lockfileText = async (worktree: string, ref: string, path: string): Promise<string | null> => {
    const shown = await git.showFile(worktree, ref, path);
    return shown.ok ? shown.text : null;
  };
  const linkNodeModules = async (branchDir: string, baseDir: string, baseRef: string): Promise<void> => {
    for (const rel of NODE_PROJECT_DIRS) {
      const installed = `${branchDir}/${rel}/node_modules`;
      if (!existsSync(installed) || existsSync(`${baseDir}/${rel}/node_modules`)) continue;
      const lockfile = `${rel === "." ? "" : `${rel}/`}package-lock.json`;
      const onBranch = await lockfileText(branchDir, "HEAD", lockfile);
      if (onBranch === null || onBranch !== (await lockfileText(branchDir, `origin/${baseRef}`, lockfile))) continue;
      mkdirSync(`${baseDir}/${rel}`, { recursive: true });
      symlinkSync(installed, `${baseDir}/${rel}/node_modules`, "dir");
    }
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
    mustStep("fetch", await git.fetchBase(a.project, a.baseRef));
    mustStep("worktree add", await git.addWorktree({ project: a.project, dir, baseRef: a.baseRef, branch }));
    mustStep("git revert", await git.revertCommit(dir, sha));
    const pushed = await git.pushWithLease(dir, branch);
    if (pushed.status !== "pushed") throw new Error(`push failed: ${P.tail(pushed.reason, 800)}`);
    const made = must("gh pr create", await exec("gh", ["pr", "create", "--base", a.baseRef, "--head", branch,
      "--title", `Revert ${a.id}: ${a.title}`, "--body", `Reverts ${a.prUrl} (code-factory live test failed after the merge).`], dir));
    await dropWorktree(a.project, dir);
    await git.deleteBranch(a.project, branch);
    return lastUrl(made);
  };

  // Slots are released by the pipeline; here the run's worktrees and branches go: the live-test directories
  // always, then every worktree and branch under `branchPrefix`.
  const cleanup = async (a: { project: string; runId: string; branchPrefix: string | null }): Promise<void> => {
    for (const dir of [liveDir(a.runId), `${liveDir(a.runId)}-revert`, redDir(a.runId)]) {
      if (existsSync(dir)) await dropWorktree(a.project, dir);
    }
    const prefix = a.branchPrefix;
    if (prefix === null) return;
    for (const w of await git.listWorktrees(a.project)) {
      if (w.ref?.startsWith(prefix)) await git.removeWorktree(a.project, w.path);
    }
    await git.pruneWorktrees(a.project);
    for (const b of await git.listBranches(a.project, prefix)) await git.deleteBranch(a.project, b);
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
    git: { rebase, verify, e2e, redCheck, push, live, revertByGit, cleanup },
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
