// The git port (cf-ports task 4, L59): every git operation the cf workflow does, named by intent, with results
// and failures as values. The adapter below is the only code that spawns `git`; its stdout/stderr parsing stops
// here. The fake (t3/tests/fakes/git.ts) and this adapter run the same contract suite
// (t3/tests/contract/git.contract.ts). Paths are working directories, `baseRef` is a branch name on `origin`
// (`main`), a plain `ref` is whatever git resolves (`HEAD`, `origin/main`, a sha).
import { execFile } from "node:child_process";

export type GitStep = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export type RebaseResult =
  | { readonly status: "ok"; readonly onto: string; readonly output: string }
  | { readonly status: "conflict"; readonly onto: string; readonly files: ReadonlyArray<string> }
  | { readonly status: "failed"; readonly onto: string; readonly reason: string };

export type PushResult =
  | { readonly status: "pushed"; readonly output: string }
  | { readonly status: "rejected"; readonly reason: string }
  | { readonly status: "failed"; readonly reason: string };

export type WorkingTree =
  | { readonly status: "clean" }
  | { readonly status: "dirty"; readonly changes: string }
  | { readonly status: "not-a-worktree"; readonly reason: string };

export type WorktreeEntry = { readonly path: string; readonly ref: string | null };

export type CommitTimes =
  | { readonly ok: true; readonly committedAt: ReadonlyArray<number> }
  | { readonly ok: false; readonly reason: string };

export type FileList =
  | { readonly ok: true; readonly files: ReadonlyArray<string> }
  | { readonly ok: false; readonly reason: string };

export type FileText =
  | { readonly ok: true; readonly text: string }
  | { readonly ok: false; readonly reason: string };

export type ChangedFile = { readonly path: string; readonly status: "added" | "modified" | "deleted" };

export type ChangedFiles =
  | { readonly ok: true; readonly files: ReadonlyArray<ChangedFile> }
  | { readonly ok: false; readonly reason: string };

export type NewWorktree = {
  readonly project: string;
  readonly dir: string;
  readonly baseRef: string;
  // null: detached at origin/<baseRef>. A name: that branch, reset to origin/<baseRef> (`-B`).
  readonly branch: string | null;
};

export interface GitPort {
  fetchBase(dir: string, baseRef: string): Promise<GitStep>;
  // The sha `ref` points to, or null when it does not resolve.
  resolveRef(dir: string, ref: string): Promise<string | null>;
  workingTree(dir: string): Promise<WorkingTree>;
  // Commits reachable from HEAD and not from `ref`; null when git cannot tell.
  commitsAhead(dir: string, ref: string): Promise<number | null>;
  // Commit times (epoch seconds) of the commits in `from..to` that touch `paths`.
  commitsBehind(dir: string, from: string, to: string, paths: ReadonlyArray<string>): Promise<CommitTimes>;
  // Rebases HEAD onto origin/<baseRef>; a conflict is aborted, so the tree is as it was.
  rebaseOnto(dir: string, baseRef: string): Promise<RebaseResult>;
  // `git push --force-with-lease -u origin HEAD:<branch>`.
  pushWithLease(dir: string, branch: string): Promise<PushResult>;
  addWorktree(args: NewWorktree): Promise<GitStep>;
  // A detached worktree of the commit `commit` itself (not of a ref that may move): a second call for the same dir fails.
  addWorktreeAt(args: { readonly project: string; readonly dir: string; readonly commit: string }): Promise<GitStep>;
  // Whether `ancestor` is `descendant` or reachable from it; null when git cannot tell (an unknown commit).
  isAncestor(dir: string, ancestor: string, descendant: string): Promise<boolean | null>;
  removeWorktree(project: string, dir: string): Promise<GitStep>;
  // Forgets worktrees whose directory is gone.
  pruneWorktrees(project: string): Promise<GitStep>;
  listWorktrees(project: string): Promise<ReadonlyArray<WorktreeEntry>>;
  // Short names of the local branches whose full ref starts with `refPrefix` (`refs/heads/cf/T-1`).
  listBranches(project: string, refPrefix: string): Promise<ReadonlyArray<string>>;
  deleteBranch(project: string, branch: string): Promise<GitStep>;
  // A new commit that undoes `sha` on HEAD; for a merge commit the first parent is kept (`-m 1`).
  revertCommit(dir: string, sha: string): Promise<GitStep>;
  // The files HEAD changed since it left `ref` (the merge base, so a base that moved on is not counted), sorted by
  // path; a rename is a deleted and an added file.
  changedFiles(dir: string, ref: string): Promise<ChangedFiles>;
  listFiles(dir: string, ref: string, path: string): Promise<FileList>;
  showFile(dir: string, ref: string, path: string): Promise<FileText>;
  // Whether git ignores `path` (relative to `dir`, need not exist) under `dir`'s .gitignore files; null when git cannot tell.
  isIgnored(dir: string, path: string): Promise<boolean | null>;
  // Added plus deleted lines of what HEAD changed since it left `ref` (the merge base); binary files count 0; null when git cannot tell.
  changedLines(dir: string, ref: string): Promise<number | null>;
}

type Ran = { readonly code: number; readonly stdout: string; readonly stderr: string };

const MAX_BUFFER_BYTES = 64 * 1024 * 1024;
const GIT_TIMEOUT_MS = 45 * 60 * 1000;

const spawnGit = (args: ReadonlyArray<string>, cwd: string): Promise<Ran> =>
  new Promise<Ran>((resolve) => {
    execFile("git", [...args], { cwd, maxBuffer: MAX_BUFFER_BYTES, timeout: GIT_TIMEOUT_MS }, (error, stdout, stderr) => {
      if (!error) return resolve({ code: 0, stdout, stderr });
      // A spawn error (bad cwd, no git) has a string code and no stderr: its message is the reason.
      resolve(typeof error.code === "number"
        ? { code: error.code, stdout, stderr }
        : { code: 1, stdout, stderr: stderr === "" ? error.message : stderr });
    });
  });

const firstLine = (text: string): string => text.split("\n").find((l) => l.trim() !== "")?.trim() ?? "";
const lines = (text: string): ReadonlyArray<string> => text.split("\n").filter((l) => l !== "");
const reasonOf = (r: Ran): string => (r.stderr.trim() !== "" ? r.stderr : r.stdout).trim();

export type GitAdapterConfig = { readonly log: (line: string) => void };

export const createGitPort = ({ log }: GitAdapterConfig): GitPort => {
  const run = async (args: ReadonlyArray<string>, cwd: string): Promise<Ran> => {
    const r = await spawnGit(args, cwd);
    if (r.code !== 0) log(`git ${args.join(" ")} (in ${cwd}) exit ${r.code}: ${firstLine(reasonOf(r))}`);
    return r;
  };
  const step = async (args: ReadonlyArray<string>, cwd: string): Promise<GitStep> => {
    const r = await run(args, cwd);
    return r.code === 0 ? { ok: true } : { ok: false, reason: reasonOf(r) };
  };
  const resolveRef = async (dir: string, ref: string): Promise<string | null> => {
    const r = await run(["rev-parse", "--verify", "--quiet", `${ref}^{commit}`], dir);
    return r.code === 0 ? r.stdout.trim() : null;
  };

  const rebaseOnto = async (dir: string, baseRef: string): Promise<RebaseResult> => {
    const onto = (await resolveRef(dir, `origin/${baseRef}`)) ?? "";
    const r = await run(["rebase", `origin/${baseRef}`], dir);
    if (r.code === 0) return { status: "ok", onto, output: `${r.stdout}${r.stderr}` };
    const unmerged = lines((await run(["diff", "--name-only", "--diff-filter=U"], dir)).stdout.trim());
    await run(["rebase", "--abort"], dir);
    if (unmerged.length > 0) return { status: "conflict", onto, files: unmerged };
    return { status: "failed", onto, reason: `${r.stdout}${r.stderr}`.trim() };
  };

  const pushWithLease = async (dir: string, branch: string): Promise<PushResult> => {
    const r = await run(["push", "--force-with-lease", "-u", "origin", `HEAD:${branch}`], dir);
    if (r.code === 0) return { status: "pushed", output: `${r.stdout}${r.stderr}` };
    const reason = reasonOf(r);
    return { status: /\[rejected\]|stale info/.test(reason) ? "rejected" : "failed", reason };
  };

  return {
    fetchBase: (dir, baseRef) => step(["fetch", "origin", baseRef], dir),
    resolveRef,
    workingTree: async (dir) => {
      const r = await run(["status", "--porcelain"], dir);
      if (r.code !== 0) return { status: "not-a-worktree", reason: reasonOf(r) };
      return r.stdout.trim() === "" ? { status: "clean" } : { status: "dirty", changes: r.stdout.trim() };
    },
    commitsAhead: async (dir, ref) => {
      const r = await run(["rev-list", "--count", `${ref}..HEAD`], dir);
      const n = Number(r.stdout.trim());
      return r.code === 0 && Number.isInteger(n) ? n : null;
    },
    commitsBehind: async (dir, from, to, paths) => {
      const r = await run(["log", "--format=%ct", `${from}..${to}`, "--", ...paths], dir);
      if (r.code !== 0) return { ok: false, reason: reasonOf(r) };
      return { ok: true, committedAt: lines(r.stdout).map(Number) };
    },
    rebaseOnto,
    pushWithLease,
    addWorktree: ({ project, dir, baseRef, branch }) =>
      step(branch === null
        ? ["worktree", "add", "--detach", dir, `origin/${baseRef}`]
        : ["worktree", "add", "-B", branch, dir, `origin/${baseRef}`], project),
    addWorktreeAt: ({ project, dir, commit }) => step(["worktree", "add", "--detach", dir, commit], project),
    isAncestor: async (dir, ancestor, descendant) => {
      const r = await run(["merge-base", "--is-ancestor", ancestor, descendant], dir);
      return r.code === 0 ? true : r.code === 1 ? false : null;
    },
    removeWorktree: (project, dir) => step(["worktree", "remove", "--force", dir], project),
    pruneWorktrees: (project) => step(["worktree", "prune"], project),
    listWorktrees: async (project) => {
      const r = await run(["worktree", "list", "--porcelain"], project);
      return r.stdout.split("\n\n").flatMap((block) => {
        const path = /^worktree (.+)$/m.exec(block)?.[1];
        return path === undefined ? [] : [{ path, ref: /^branch (.+)$/m.exec(block)?.[1] ?? null }];
      });
    },
    listBranches: async (project, refPrefix) =>
      lines((await run(["for-each-ref", "--format=%(refname:short)", `${refPrefix}*`], project)).stdout),
    deleteBranch: (project, branch) => step(["branch", "-D", branch], project),
    revertCommit: async (dir, sha) => {
      const parents = await run(["rev-list", "--parents", "-n", "1", sha], dir);
      if (parents.code !== 0) return { ok: false, reason: reasonOf(parents) };
      const isMerge = parents.stdout.trim().split(/\s+/).length - 1 > 1;
      return step(isMerge ? ["revert", "--no-edit", "-m", "1", sha] : ["revert", "--no-edit", sha], dir);
    },
    changedFiles: async (dir, ref) => {
      const r = await run(["diff", "--name-status", "--no-renames", `${ref}...HEAD`], dir);
      if (r.code !== 0) return { ok: false, reason: reasonOf(r) };
      const files = lines(r.stdout).flatMap((line): ReadonlyArray<ChangedFile> => {
        const [code, path] = line.split("\t");
        const status = code === "A" ? "added" : code === "D" ? "deleted" : "modified";
        return path === undefined ? [] : [{ path, status }];
      });
      return { ok: true, files: [...files].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0)) };
    },
    listFiles: async (dir, ref, path) => {
      const r = await run(["ls-tree", "-r", "--name-only", ref, "--", path], dir);
      return r.code === 0 ? { ok: true, files: lines(r.stdout) } : { ok: false, reason: reasonOf(r) };
    },
    showFile: async (dir, ref, path) => {
      const r = await run(["show", `${ref}:${path}`], dir);
      return r.code === 0 ? { ok: true, text: r.stdout } : { ok: false, reason: reasonOf(r) };
    },
    isIgnored: async (dir, path) => {
      const r = await run(["check-ignore", "-q", "--", path], dir);
      return r.code === 0 ? true : r.code === 1 ? false : null;
    },
    changedLines: async (dir, ref) => {
      const r = await run(["diff", "--numstat", "--no-renames", `${ref}...HEAD`], dir);
      if (r.code !== 0) return null;
      // A binary file shows "-" for both counts.
      return lines(r.stdout).reduce((sum, line) => {
        const [added, deleted] = line.split("\t");
        return sum + (Number(added) || 0) + (Number(deleted) || 0);
      }, 0);
    },
  };
};
