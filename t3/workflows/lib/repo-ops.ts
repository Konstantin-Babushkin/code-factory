// The I/O the cf@5 pipeline still does itself: the git composites (rebase, verify, e2e, red check, push, the live test,
// the revert by git, cleanup) over the git port (ports/git.ts), the shell port (ports/shell.ts) and the GitHub port
// (ports/github.ts), and the prompt and repo-config files. Moved out of cf.ts unchanged in behaviour (cf-ports task 3);
// the files go behind the host port (task 10). Plain promises, no T3 globals; pipeline.ts sees only the type
// GitOps it declares. policy.ts comes in as an argument (a static import would be served from the
// T3 module cache after a change there); cf.ts imports this file dynamically with its mtime in the URL.
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import type { GitHubPort } from "./ports/github.ts";
import type { GitPort, GitStep } from "./ports/git.ts";
import type * as PolicyModule from "./policy.ts";
import type { Check, GitOps, Live, Pushed, RedCheck, Rebase } from "./pipeline.ts";
import type { ShellPort } from "./ports/shell.ts";

export type RepoOpsConfig = {
  readonly policy: typeof PolicyModule;
  readonly shell: ShellPort;
  readonly git: GitPort;
  readonly github: GitHubPort;
  readonly tempDir?: string;
  readonly now?: () => number;
};
export type RepoOps = { readonly git: GitOps };

const VERIFY_TIMEOUT_MINUTES = 45;
const E2E_TIMEOUT_MINUTES = 60;
const RED_TEST_TIMEOUT_MINUTES = 10;
// Directories whose npm dependencies the red check's tests may import.
const NODE_PROJECT_DIRS: ReadonlyArray<string> = [".", "t3"];

export const createRepoOps = (cfg: RepoOpsConfig): RepoOps => {
  const P = cfg.policy;
  const git = cfg.git;
  const tempDir = cfg.tempDir ?? tmpdir();
  const now = cfg.now ?? Date.now;
  const mustStep = (what: string, s: GitStep): void => {
    if (!s.ok) throw new Error(`${what} failed: ${P.tail(s.reason, 800)}`);
  };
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

  // A revert PR when `pullRequests.act(pr, "revert")` is not available: `git revert` of the merge commit on
  // cf/<id>-revert, then a ready (not draft) PR. A re-run finds the PR it made.
  const revertByGit = async (a: { project: string; baseRef: string; runId: string; prUrl: string; id: string; title: string }): Promise<string> => {
    const branch = `cf/${a.id}-revert`;
    const existing = await cfg.github.findPrForBranch(a.project, branch);
    if (existing.kind === "found") return existing.url;
    if (existing.kind === "failed") throw new Error(existing.reason);
    const read = await cfg.github.readPr({ project: a.project, url: a.prUrl });
    if (read.kind !== "read") throw new Error(`revert: ${P.prFailureText(read)}`);
    const sha = read.pr.mergeCommit ?? "";
    if (!P.isSha(sha)) throw new Error("revert: the PR has no merge commit");
    const dir = `${liveDir(a.runId)}-revert`;
    await dropWorktree(a.project, dir);
    mustStep("fetch", await git.fetchBase(a.project, a.baseRef));
    mustStep("worktree add", await git.addWorktree({ project: a.project, dir, baseRef: a.baseRef, branch }));
    mustStep("git revert", await git.revertCommit(dir, sha));
    const pushed = await git.pushWithLease(dir, branch);
    if (pushed.status !== "pushed") throw new Error(`push failed: ${P.tail(pushed.reason, 800)}`);
    const made = await cfg.github.createPr({ cwd: dir, base: a.baseRef, head: branch, isDraft: false,
      title: `Revert ${a.id}: ${a.title}`, body: `Reverts ${a.prUrl} (code-factory live test failed after the merge).` });
    if (made.kind !== "created") throw new Error(made.reason);
    await dropWorktree(a.project, dir);
    await git.deleteBranch(a.project, branch);
    return made.url;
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

  return { git: { rebase, verify, e2e, redCheck, push, live, revertByGit, cleanup } };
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
