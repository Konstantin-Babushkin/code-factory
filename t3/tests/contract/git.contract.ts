// The git port's contract (cf-ports task 4, docs/design/cf-ports.md rule 4): one suite, run against the fake
// (tests/fakes/git.ts) and the real adapter on temp and bare repos (git-real-scene.ts). A scenario on the fake is
// only worth what this suite proves, so a behaviour the pipeline relies on belongs here. Both runners call
// `defineGitContract`; the suite sets the world up through `GitScene` and reads the result through the port.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { GitPort } from "../../workflows/lib/ports/git.ts";

// Files of a commit by path; null deletes the path.
export type Files = Readonly<Record<string, string | null>>;

export interface GitScene {
  readonly port: GitPort;
  // A bare remote whose `main` has one commit with `files`; returns its id.
  createRemote(files: Files): Promise<string>;
  // A working clone of the remote, on `main`; returns its directory.
  clone(remote: string): Promise<string>;
  // A directory that exists and is no git repository.
  plainDir(): Promise<string>;
  // A path that does not exist yet (for a new worktree).
  newDir(): Promise<string>;
  // A commit on the checked-out branch of `dir`; `at` is its time in epoch seconds.
  commit(dir: string, files: Files, message: string, at?: number): Promise<string>;
  checkout(dir: string, branch: string, create: boolean): Promise<void>;
  // A plain `git push -u origin <branch>` to build the remote's history; no lease involved.
  pushBranch(dir: string, branch: string): Promise<void>;
  // Merges `branch` into the checked-out branch with a merge commit; returns it.
  mergeNoFastForward(dir: string, branch: string): Promise<string>;
  writeUntracked(dir: string, path: string, text: string): Promise<void>;
  remoteHead(remote: string, branch: string): Promise<string | null>;
}

export type OpenScene = () => Promise<{ readonly scene: GitScene; readonly dispose: () => Promise<void> }>;

const sha = (value: string | null): string => {
  assert.ok(value !== null && /^[0-9a-f]{40}$/.test(value), `expected a sha, got ${String(value)}`);
  return value;
};

export const defineGitContract = (open: OpenScene): void => {
  const scenario = (name: string, body: (scene: GitScene) => Promise<void>): void => {
    test(name, async () => {
      const { scene, dispose } = await open();
      try {
        await body(scene);
      } finally {
        await dispose();
      }
    });
  };

  scenario("fetchBase brings in what another clone pushed to the base branch", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const other = await s.clone(remote);
    const before = await s.port.resolveRef(mine, "origin/main");
    const pushed = await s.commit(other, { "b.txt": "2" }, "other work");
    await s.pushBranch(other, "main");
    assert.deepEqual(await s.port.fetchBase(mine, "main"), { ok: true });
    assert.equal(await s.port.resolveRef(mine, "origin/main"), pushed);
    assert.notEqual(before, pushed);
  });

  scenario("fetchBase fails as a value outside a repository and for a branch the remote lacks", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const outside = await s.port.fetchBase(await s.plainDir(), "main");
    assert.equal(outside.ok, false);
    const missing = await s.port.fetchBase(mine, "no-such-branch");
    assert.equal(missing.ok, false);
  });

  scenario("resolveRef gives the sha of HEAD and of a remote branch, and null for a name that does not exist", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const head = sha(await s.port.resolveRef(mine, "HEAD"));
    assert.equal(await s.port.resolveRef(mine, "origin/main"), head);
    assert.equal(await s.port.resolveRef(mine, head), head);
    assert.equal(await s.port.resolveRef(mine, "origin/no-such-branch"), null);
  });

  scenario("workingTree tells clean, dirty and not a worktree", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    assert.deepEqual(await s.port.workingTree(mine), { status: "clean" });
    await s.writeUntracked(mine, "scratch.txt", "x");
    const dirty = await s.port.workingTree(mine);
    assert.equal(dirty.status, "dirty");
    assert.match(dirty.status === "dirty" ? dirty.changes : "", /scratch\.txt/);
    assert.equal((await s.port.workingTree(await s.plainDir())).status, "not-a-worktree");
  });

  scenario("commitsAhead counts the branch's own commits and is null for a ref git cannot read", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    assert.equal(await s.port.commitsAhead(mine, "origin/main"), 0);
    await s.checkout(mine, "feat", true);
    await s.commit(mine, { "f1.txt": "1" }, "one");
    await s.commit(mine, { "f2.txt": "2" }, "two");
    assert.equal(await s.port.commitsAhead(mine, "origin/main"), 2);
    assert.equal(await s.port.commitsAhead(mine, "origin/no-such-branch"), null);
  });

  scenario("rebaseOnto puts the branch on top of the fetched base when nothing conflicts", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const other = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    await s.commit(mine, { "feature.txt": "f" }, "feature");
    const moved = await s.commit(other, { "other.txt": "o" }, "base moved");
    await s.pushBranch(other, "main");
    assert.deepEqual(await s.port.fetchBase(mine, "main"), { ok: true });
    const result = await s.port.rebaseOnto(mine, "main");
    assert.equal(result.status, "ok");
    assert.equal(result.onto, moved);
    assert.equal(await s.port.commitsAhead(mine, "origin/main"), 1);
    assert.deepEqual(await s.port.showFile(mine, "HEAD", "other.txt"), { ok: true, text: "o" });
    assert.deepEqual(await s.port.showFile(mine, "HEAD", "feature.txt"), { ok: true, text: "f" });
  });

  scenario("rebaseOnto on a branch already on the base changes nothing", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    const own = await s.commit(mine, { "feature.txt": "f" }, "feature");
    const result = await s.port.rebaseOnto(mine, "main");
    assert.equal(result.status, "ok");
    assert.equal(await s.port.resolveRef(mine, "HEAD"), own);
  });

  scenario("rebaseOnto reports the conflicting files and leaves the branch as it was", async (s) => {
    const remote = await s.createRemote({ "a.txt": "base", "b.txt": "base" });
    const mine = await s.clone(remote);
    const other = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    const own = await s.commit(mine, { "a.txt": "mine" }, "my change");
    const moved = await s.commit(other, { "a.txt": "theirs" }, "their change");
    await s.pushBranch(other, "main");
    assert.deepEqual(await s.port.fetchBase(mine, "main"), { ok: true });
    const result = await s.port.rebaseOnto(mine, "main");
    assert.deepEqual(result, { status: "conflict", onto: moved, files: ["a.txt"] });
    assert.equal(await s.port.resolveRef(mine, "HEAD"), own);
    assert.deepEqual(await s.port.workingTree(mine), { status: "clean" });
  });

  scenario("rebaseOnto fails as a value when the base was never fetched", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const result = await s.port.rebaseOnto(mine, "no-such-branch");
    assert.equal(result.status, "failed");
  });

  scenario("pushWithLease publishes the branch, again after more commits", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    const first = await s.commit(mine, { "f.txt": "1" }, "one");
    const pushed = await s.port.pushWithLease(mine, "feat");
    assert.equal(pushed.status, "pushed");
    assert.equal(await s.remoteHead(remote, "feat"), first);
    const second = await s.commit(mine, { "f.txt": "2" }, "two");
    assert.equal((await s.port.pushWithLease(mine, "feat")).status, "pushed");
    assert.equal(await s.remoteHead(remote, "feat"), second);
  });

  scenario("pushWithLease is rejected, and the remote keeps the other writer's commit, when the remote moved", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    await s.commit(mine, { "f.txt": "1" }, "mine one");
    assert.equal((await s.port.pushWithLease(mine, "feat")).status, "pushed");

    const other = await s.clone(remote);
    await s.checkout(other, "feat", false);
    const theirs = await s.commit(other, { "g.txt": "theirs" }, "their commit");
    assert.equal((await s.port.pushWithLease(other, "feat")).status, "pushed");

    await s.commit(mine, { "f.txt": "2" }, "mine two");
    const rejected = await s.port.pushWithLease(mine, "feat");
    assert.equal(rejected.status, "rejected");
    assert.equal(await s.remoteHead(remote, "feat"), theirs);
  });

  scenario("pushWithLease fails as a value outside a repository", async (s) => {
    const result = await s.port.pushWithLease(await s.plainDir(), "feat");
    assert.equal(result.status, "failed");
  });

  scenario("addWorktree detached starts at the fetched base and removeWorktree takes it away", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const project = await s.clone(remote);
    const dir = await s.newDir();
    assert.deepEqual(await s.port.addWorktree({ project, dir, baseRef: "main", branch: null }), { ok: true });
    assert.equal(await s.port.resolveRef(dir, "HEAD"), await s.port.resolveRef(project, "origin/main"));
    assert.deepEqual((await s.port.listWorktrees(project)).find((w) => w.path === dir), { path: dir, ref: null });
    assert.deepEqual(await s.port.removeWorktree(project, dir), { ok: true });
    assert.equal((await s.port.listWorktrees(project)).some((w) => w.path === dir), false);
    assert.deepEqual(await s.port.pruneWorktrees(project), { ok: true });
  });

  scenario("addWorktree with a branch resets it to the base, lists under its ref, and the branch goes with deleteBranch", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const project = await s.clone(remote);
    const dir = await s.newDir();
    const added = await s.port.addWorktree({ project, dir, baseRef: "main", branch: "cf/T-1-revert" });
    assert.deepEqual(added, { ok: true });
    assert.deepEqual((await s.port.listWorktrees(project)).find((w) => w.path === dir), { path: dir, ref: "refs/heads/cf/T-1-revert" });
    assert.deepEqual(await s.port.listBranches(project, "refs/heads/cf/T-1"), ["cf/T-1-revert"]);
    assert.equal((await s.port.deleteBranch(project, "cf/T-1-revert")).ok, false, "a branch checked out in a worktree stays");
    assert.deepEqual(await s.port.removeWorktree(project, dir), { ok: true });
    assert.deepEqual(await s.port.deleteBranch(project, "cf/T-1-revert"), { ok: true });
    assert.deepEqual(await s.port.listBranches(project, "refs/heads/cf/T-1"), []);
    assert.equal((await s.port.deleteBranch(project, "cf/T-1-revert")).ok, false);
  });

  scenario("addWorktree and removeWorktree fail as values for a missing base and an unknown directory", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const project = await s.clone(remote);
    const dir = await s.newDir();
    assert.equal((await s.port.addWorktree({ project, dir, baseRef: "no-such-branch", branch: null })).ok, false);
    assert.equal((await s.port.removeWorktree(project, dir)).ok, false);
  });

  scenario("addWorktreeAt makes a detached worktree of that commit, not of the base that moved on, and fails as a value for an unknown commit or a taken dir", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const project = await s.clone(remote);
    const first = sha(await s.port.resolveRef(project, "HEAD"));
    const second = await s.commit(project, { "b.txt": "2" }, "work");
    const dir = await s.newDir();
    assert.deepEqual(await s.port.addWorktreeAt({ project, dir, commit: first }), { ok: true });
    assert.equal(await s.port.resolveRef(dir, "HEAD"), first);
    assert.deepEqual((await s.port.listWorktrees(project)).find((w) => w.path === dir), { path: dir, ref: null });
    assert.equal((await s.port.addWorktreeAt({ project, dir, commit: second })).ok, false, "the dir is taken");
    assert.deepEqual(await s.port.removeWorktree(project, dir), { ok: true });
    assert.equal((await s.port.addWorktreeAt({ project, dir: await s.newDir(), commit: "0".repeat(40) })).ok, false);
  });

  scenario("isAncestor is true for a commit and its descendants, false for a side branch, and null for a commit git does not know", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const base = sha(await s.port.resolveRef(mine, "HEAD"));
    await s.checkout(mine, "side", true);
    const onSide = await s.commit(mine, { "c.txt": "3" }, "on side");
    await s.checkout(mine, "main", false);
    const onMain = await s.commit(mine, { "b.txt": "2" }, "on main");
    assert.equal(await s.port.isAncestor(mine, base, onMain), true);
    assert.equal(await s.port.isAncestor(mine, onMain, onMain), true);
    assert.equal(await s.port.isAncestor(mine, onMain, base), false);
    assert.equal(await s.port.isAncestor(mine, onMain, onSide), false);
    assert.equal(await s.port.isAncestor(mine, "0".repeat(40), onMain), null);
    assert.equal(await s.port.isAncestor(await s.plainDir(), base, onMain), null);
  });

  scenario("listBranches matches a ref prefix only", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    for (const branch of ["cf/T-1-a", "cf/T-1-a--retry", "cf/T-2-b"]) await s.checkout(mine, branch, true);
    assert.deepEqual(await s.port.listBranches(mine, "refs/heads/cf/T-1-a"), ["cf/T-1-a", "cf/T-1-a--retry"]);
    assert.deepEqual(await s.port.listBranches(mine, "refs/heads/cf/T-3"), []);
  });

  scenario("revertCommit undoes a merge commit against its first parent", async (s) => {
    const remote = await s.createRemote({ "base.txt": "base" });
    const mine = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    await s.commit(mine, { "feature.txt": "f" }, "feature");
    await s.checkout(mine, "main", false);
    const merge = await s.mergeNoFastForward(mine, "feat");
    await s.pushBranch(mine, "main");
    const dir = await s.newDir();
    assert.deepEqual(await s.port.addWorktree({ project: mine, dir, baseRef: "main", branch: "cf/T-1-revert" }), { ok: true });
    assert.deepEqual(await s.port.revertCommit(dir, merge), { ok: true });
    assert.equal((await s.port.showFile(dir, "HEAD", "feature.txt")).ok, false, "the merged file is gone");
    assert.deepEqual(await s.port.showFile(dir, "HEAD", "base.txt"), { ok: true, text: "base" });
    assert.notEqual(await s.port.resolveRef(dir, "HEAD"), merge);
  });

  scenario("revertCommit undoes a plain commit, and fails as a value for an unknown sha", async (s) => {
    const remote = await s.createRemote({ "base.txt": "base" });
    const mine = await s.clone(remote);
    const change = await s.commit(mine, { "x.txt": "x" }, "add x");
    await s.pushBranch(mine, "main");
    const dir = await s.newDir();
    assert.deepEqual(await s.port.addWorktree({ project: mine, dir, baseRef: "main", branch: null }), { ok: true });
    assert.deepEqual(await s.port.revertCommit(dir, change), { ok: true });
    assert.equal((await s.port.showFile(dir, "HEAD", "x.txt")).ok, false);
    assert.equal((await s.port.revertCommit(dir, "0".repeat(40))).ok, false);
  });

  scenario("commitsBehind lists the times of the commits that touch the paths, newest first", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    const from = sha(await s.port.resolveRef(mine, "HEAD"));
    await s.commit(mine, { "t3/x.ts": "1" }, "t3 change", 1_700_000_000);
    await s.commit(mine, { "docs/y.md": "1" }, "docs change", 1_700_000_100);
    await s.commit(mine, { "infra/z.sh": "1" }, "infra change", 1_700_000_200);
    await s.pushBranch(mine, "main");
    const behind = await s.port.commitsBehind(mine, from, "origin/main", ["t3", "infra", "Makefile"]);
    assert.deepEqual(behind, { ok: true, committedAt: [1_700_000_200, 1_700_000_000] });
    assert.deepEqual(await s.port.commitsBehind(mine, from, "origin/main", ["Makefile"]), { ok: true, committedAt: [] });
    assert.equal((await s.port.commitsBehind(mine, "0".repeat(40), "origin/main", ["t3"])).ok, false);
  });

  scenario("changedFiles lists what the branch added, modified and deleted since it left the base, not what the base did meanwhile", async (s) => {
    const remote = await s.createRemote({ "keep.txt": "1", "edit.txt": "1", "gone.txt": "1" });
    const mine = await s.clone(remote);
    const other = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    assert.deepEqual(await s.port.changedFiles(mine, "origin/main"), { ok: true, files: [] });
    await s.commit(mine, { "new/b.txt": "b", "edit.txt": "2", "gone.txt": null }, "branch work");
    await s.commit(mine, { "a.txt": "a" }, "more work");
    await s.commit(other, { "base-only.txt": "x" }, "base moved");
    await s.pushBranch(other, "main");
    assert.deepEqual(await s.port.fetchBase(mine, "main"), { ok: true });
    assert.deepEqual(await s.port.changedFiles(mine, "origin/main"), {
      ok: true,
      files: [
        { path: "a.txt", status: "added" },
        { path: "edit.txt", status: "modified" },
        { path: "gone.txt", status: "deleted" },
        { path: "new/b.txt", status: "added" },
      ],
    });
  });

  scenario("changedFiles fails as a value for a ref git cannot read", async (s) => {
    const remote = await s.createRemote({ "a.txt": "1" });
    const mine = await s.clone(remote);
    assert.equal((await s.port.changedFiles(mine, "origin/no-such-branch")).ok, false);
    assert.equal((await s.port.changedFiles(await s.plainDir(), "origin/main")).ok, false);
  });

  scenario("listFiles and showFile read a ref without a checkout", async (s) => {
    const remote = await s.createRemote({ "docs/debt/b.md": "B", "docs/debt/a.md": "A", "src/x.ts": "x" });
    const mine = await s.clone(remote);
    assert.deepEqual(await s.port.listFiles(mine, "origin/main", "docs/debt"), { ok: true, files: ["docs/debt/a.md", "docs/debt/b.md"] });
    assert.deepEqual(await s.port.listFiles(mine, "origin/main", "docs/ideas"), { ok: true, files: [] });
    assert.equal((await s.port.listFiles(mine, "origin/no-such-branch", "docs")).ok, false);
    assert.deepEqual(await s.port.showFile(mine, "origin/main", "docs/debt/a.md"), { ok: true, text: "A" });
    assert.equal((await s.port.showFile(mine, "origin/main", "docs/debt/missing.md")).ok, false);
  });

  scenario("isIgnored follows the .gitignore of the checkout and says null where git cannot tell", async (s) => {
    const remote = await s.createRemote({ ".gitignore": "/.pr-walkthroughs/\n", "a.txt": "1" });
    const mine = await s.clone(remote);
    assert.equal(await s.port.isIgnored(mine, ".pr-walkthroughs/7.html"), true);
    assert.equal(await s.port.isIgnored(mine, "docs/7.html"), false);
    assert.equal(await s.port.isIgnored(await s.plainDir(), ".pr-walkthroughs/7.html"), null);
    const bare = await s.createRemote({ "a.txt": "1" });
    assert.equal(await s.port.isIgnored(await s.clone(bare), ".pr-walkthroughs/7.html"), false);
  });

  scenario("changedLines counts added and deleted lines since the branch left the base, not what the base did meanwhile", async (s) => {
    const remote = await s.createRemote({ "edit.txt": "a\nb\nc\n", "gone.txt": "x\ny\n" });
    const mine = await s.clone(remote);
    const other = await s.clone(remote);
    await s.checkout(mine, "feat", true);
    assert.equal(await s.port.changedLines(mine, "origin/main"), 0);
    await s.commit(mine, { "new.txt": "1\n2\n3\n", "edit.txt": "a\nB\nc\n", "gone.txt": null }, "branch work");
    await s.commit(other, { "base-only.txt": "p\nq\nr\ns\n" }, "base moved");
    await s.pushBranch(other, "main");
    assert.deepEqual(await s.port.fetchBase(mine, "main"), { ok: true });
    assert.equal(await s.port.changedLines(mine, "origin/main"), 3 + 2 + 2);
    assert.equal(await s.port.changedLines(mine, "origin/no-such-branch"), null);
    assert.equal(await s.port.changedLines(await s.plainDir(), "origin/main"), null);
  });
};
