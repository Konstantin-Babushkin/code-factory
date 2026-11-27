// The I/O the cf pipeline still does itself: the git composites (rebase, verify, e2e, red check, push, the live test,
// the revert by git, cleanup) over the git port (ports/git.ts), the shell port (ports/shell.ts) and the GitHub port
// (ports/github.ts), with the scratch files of a worktree behind the host port (ports/host.ts, task 10). Moved out of
// cf.ts unchanged in behaviour (cf-ports task 3). Plain promises, no T3 globals; pipeline.ts sees only the type
// GitOps it declares. policy.ts comes in as an argument (a static import would be served from the
// T3 module cache after a change there); cf.ts imports this file dynamically with its mtime in the URL.
import type { GitHubPort } from "./ports/github.ts";
import type { GitPort, GitStep } from "./ports/git.ts";
import type { HostPort, HostStep } from "./ports/host.ts";
import type * as PolicyModule from "./policy.ts";
import type { Check, GitOps, Live, PostBase, Pushed, RedCheck, Rebase } from "./pipeline.ts";
import type { ShellPort } from "./ports/shell.ts";

export type RepoOpsConfig = {
  readonly policy: typeof PolicyModule;
  readonly shell: ShellPort;
  readonly git: GitPort;
  readonly github: GitHubPort;
  readonly host: HostPort;
  readonly tempDir?: string;
  // Where the host daemon sees the same files at the same path (CF_LIVE_ROOT); null: not set. Read at each use.
  readonly liveRoot?: () => string | null;
  readonly log?: (line: string) => void;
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
  const host = cfg.host;
  const tempDir = cfg.tempDir ?? host.tempDir();
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const now = cfg.now ?? Date.now;
  const mustStep = (what: string, s: GitStep | HostStep): void => {
    if (!s.ok) throw new Error(`${what} failed: ${P.tail(s.reason, 800)}`);
  };
  const liveDir = (runId: string) => `${tempDir}/${P.liveDirName(runId)}`;
  const redDir = (runId: string) => `${tempDir}/${P.redDirName(runId)}`;
  const liveRoot = cfg.liveRoot ?? ((): string | null => {
    const root = host.env("CF_LIVE_ROOT");
    return root === null || root === "" ? null : root;
  });
  const postDir = (root: string, runId: string) => `${root.replace(/\/+$/, "")}/${P.postDirName(runId)}`;

  // The one place a run's directory is removed recursively: the policy decides first, so a refused path is
  // untouched by git and by the host, and there is no other path to fall back to. `root` is the directory the run's
  // directory must be a direct child of: the temp dir, or CF_LIVE_ROOT for the merged base.
  const dropWorktree = async (project: string, dir: string, root: string = tempDir): Promise<void> => {
    const removal = P.runDirRemoval(root, dir);
    if (!removal.ok) {
      log(`repo-ops: refused to remove ${dir}: ${removal.reason}`);
      throw new Error(`refused to remove ${dir}: ${removal.reason}`);
    }
    await git.removeWorktree(project, dir);
    mustStep(`remove ${dir}`, host.removeTree(dir));
    await git.pruneWorktrees(project);
  };

  const addBaseWorktree = async (project: string, dir: string, baseRef: string, branch: string | null): Promise<void> => {
    mustStep("fetch", await git.fetchBase(project, baseRef));
    mustStep("worktree add", await git.addWorktree({ project, dir, baseRef, branch }));
  };

  const pushOrThrow = async (dir: string, branch: string): Promise<string> => {
    const pushed = await git.pushWithLease(dir, branch);
    if (pushed.status !== "pushed") throw new Error(`push failed: ${P.tail(pushed.reason, 800)}`);
    return pushed.output;
  };

  const headOf = async (dir: string): Promise<string> => (await git.resolveRef(dir, "HEAD")) ?? "";

  const rebase = async (worktree: string, baseRef: string): Promise<Rebase> => {
    mustStep("fetch", await git.fetchBase(worktree, baseRef));
    const r = await git.rebaseOnto(worktree, baseRef);
    if (r.status === "ok") return { ok: true, onto: r.onto, detail: P.tail(r.output, 400) };
    return { ok: false, onto: r.onto, detail: r.status === "conflict" ? r.files.join("\n") : P.tail(r.reason, 1500) };
  };

  const verify = async (worktree: string, baseRef: string, command: string): Promise<Check> => {
    const head = await headOf(worktree);
    const tree = await git.workingTree(worktree);
    if (tree.status === "not-a-worktree") return { ok: false, reason: "not a git worktree", head, tail: P.tail(tree.reason) };
    if (tree.status === "dirty") return { ok: false, reason: "uncommitted changes", head, tail: P.tail(tree.changes) };
    if ((await git.commitsAhead(worktree, `origin/${baseRef}`)) === 0) return { ok: false, reason: "no commits on the branch", head, tail: "" };
    const v = await cfg.shell.runConfigured(command, { cwd: worktree, timeoutMinutes: VERIFY_TIMEOUT_MINUTES });
    return { ...P.describeRun("verify", v), head };
  };

  const e2e = async (worktree: string, command: string | null): Promise<Check> => {
    const head = await headOf(worktree);
    const v = await cfg.shell.runConfigured(command ?? "true", { cwd: worktree, timeoutMinutes: E2E_TIMEOUT_MINUTES });
    return { ...P.describeRun("e2e", v), head };
  };

  const push = async (worktree: string, branch: string): Promise<Pushed> => {
    const output = await pushOrThrow(worktree, branch);
    return { at: new Date(now()).toISOString(), log: P.tail(output, 400) };
  };

  // The post-merge command in a fresh detached worktree of origin/<base>. Safe to run twice: the directory is
  // derived from the run id and removed first (the command's own deploy may reload T3, which interrupts the
  // step and runs it again).
  const live = async (a: { project: string; baseRef: string; runId: string; command: string; timeoutMinutes: number }): Promise<Live> => {
    const dir = liveDir(a.runId);
    await dropWorktree(a.project, dir);
    await addBaseWorktree(a.project, dir, a.baseRef, null);
    const head = await headOf(dir);
    const v = await cfg.shell.runConfigured(a.command, { cwd: dir, timeoutMinutes: a.timeoutMinutes });
    await dropWorktree(a.project, dir);
    return { ok: "ok" in v, head, tail: v.tail };
  };

  // L61 task 4: the merged base, as it is now. Fetches the base, takes the tip of origin/<base>, requires the PR's merge commit to
  // be on it, and makes a detached worktree of that very commit under CF_LIVE_ROOT (a ref that moves on is not followed). Every
  // way it cannot is a value, never a pass: no root, a merge commit that is not on the base, a worktree that cannot be made.
  // Safe to run twice: the directory comes from the run id and is removed first.
  const prepareBase = async (a: { project: string; baseRef: string; runId: string; mergeCommit: string | null }): Promise<PostBase> => {
    const root = liveRoot();
    const merge = a.mergeCommit ?? "";
    const refused = (outcome: PostBase["outcome"], detail: string, tip = ""): PostBase => ({ outcome, tip, mergeCommit: merge, dir: "", detail });
    if (root === null) return refused("no-live-root", "CF_LIVE_ROOT is not set");
    if (!P.isSha(a.mergeCommit)) return refused("not-on-base", "GitHub reports no merge commit for the PR");
    const dir = postDir(root, a.runId);
    try {
      const fetched = await git.fetchBase(a.project, a.baseRef);
      if (!fetched.ok) return refused("not-on-base", `fetching origin/${a.baseRef} failed: ${P.tail(fetched.reason, 400)}`);
      const tip = await git.resolveRef(a.project, `origin/${a.baseRef}`);
      if (!P.isSha(tip)) return refused("not-on-base", `origin/${a.baseRef} does not resolve after the fetch`);
      const isOnBase = await git.isAncestor(a.project, a.mergeCommit, tip);
      if (isOnBase !== true) {
        return refused("not-on-base", `merge commit ${a.mergeCommit} is ${isOnBase === false ? "not an ancestor of" : "unknown next to"} the tip ${tip} of origin/${a.baseRef}`, tip);
      }
      await dropWorktree(a.project, dir, root);
      mustStep("worktree add", await git.addWorktreeAt({ project: a.project, dir, commit: tip }));
      return { outcome: "ready", tip, mergeCommit: a.mergeCommit, dir, detail: "" };
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      log(`repo-ops: merged base worktree ${dir} failed: ${detail}`);
      return refused("worktree-failed", P.tail(detail, 800));
    }
  };

  const commandIn = async (a: { dir: string; command: string; timeoutMinutes: number }): Promise<Live> => {
    const head = await headOf(a.dir);
    const v = await cfg.shell.runConfigured(a.command, { cwd: a.dir, timeoutMinutes: a.timeoutMinutes });
    return { ok: "ok" in v, head, tail: v.tail };
  };

  // After the check, always: the merged base's worktree goes. "" when it is gone, else why not (the end hook tries again).
  const dropBase = async (a: { project: string; runId: string }): Promise<string> => {
    const root = liveRoot();
    if (root === null) return "";
    try {
      await dropWorktree(a.project, postDir(root, a.runId), root);
      return "";
    } catch (error) {
      return P.tail(error instanceof Error ? error.message : String(error), 800);
    }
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
      await addBaseWorktree(a.project, dir, a.baseRef, null);
      await linkNodeModules(a.worktree, dir, a.baseRef);
      for (const t of tests) {
        const shown = await git.showFile(a.worktree, "HEAD", t.path);
        if (!shown.ok) throw new Error(`read ${t.path} failed: ${P.tail(shown.reason, 800)}`);
        mustStep(`write ${t.path}`, host.writeFile(`${dir}/${t.path}`, shown.text));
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
      if (!host.pathExists(installed) || host.pathExists(`${baseDir}/${rel}/node_modules`)) continue;
      const lockfile = `${rel === "." ? "" : `${rel}/`}package-lock.json`;
      const onBranch = await lockfileText(branchDir, "HEAD", lockfile);
      if (onBranch === null || onBranch !== (await lockfileText(branchDir, `origin/${baseRef}`, lockfile))) continue;
      mustStep(`link ${rel}/node_modules`, host.linkDir(installed, `${baseDir}/${rel}/node_modules`));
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
    const sha = read.pr.mergeCommit;
    if (!P.isSha(sha)) throw new Error("revert: the PR has no merge commit");
    const dir = `${liveDir(a.runId)}-revert`;
    await dropWorktree(a.project, dir);
    await addBaseWorktree(a.project, dir, a.baseRef, branch);
    mustStep("git revert", await git.revertCommit(dir, sha));
    await pushOrThrow(dir, branch);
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
      await dropWorktree(a.project, dir);
    }
    const root = liveRoot();
    if (root !== null) await dropWorktree(a.project, postDir(root, a.runId), root);
    const prefix = a.branchPrefix;
    if (prefix === null) return;
    for (const w of await git.listWorktrees(a.project)) {
      if (w.ref?.startsWith(prefix)) await git.removeWorktree(a.project, w.path);
    }
    await git.pruneWorktrees(a.project);
    for (const b of await git.listBranches(a.project, prefix)) await git.deleteBranch(a.project, b);
  };

  const head = (worktree: string): Promise<string | null> => git.resolveRef(worktree, "HEAD");

  return { git: { rebase, head, verify, e2e, redCheck, push, live, prepareBase, commandIn, dropBase, revertByGit, cleanup } };
};
