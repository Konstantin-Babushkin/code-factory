// What the cf@5 pipeline sees of git through repo-ops, on the fake git (its behaviour is pinned by the git contract):
// a conflict, a refused push, a dirty tree and the cleanup of a run's worktrees and branches.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeShell } from "./fakes/shell.ts";

const setup = async () => {
  const git = new FakeGit();
  const remote = await git.createRemote({ "a.txt": "base" });
  const project = await git.clone(remote);
  const ops = createRepoOps({ policy, git, shell: new FakeShell(), exec: async (cmd) => ({ code: 0, out: `ran ${cmd}` }) });
  return { git, remote, project, ops };
};

test("rebase: a conflict is reported as the conflicting file names and the branch stays as it was", async () => {
  const { git, remote, project, ops } = await setup();
  const other = await git.clone(remote);
  await git.checkout(project, "feat", true);
  const own = await git.commit(project, { "a.txt": "mine" }, "mine");
  await git.commit(other, { "a.txt": "theirs" }, "theirs");
  await git.pushBranch(other, "main");
  const rebase = await ops.git.rebase(project, "main");
  assert.equal(rebase.ok, false);
  assert.equal(rebase.detail, "a.txt");
  assert.equal(await git.resolveRef(project, "HEAD"), own);
});

test("rebase: a branch behind the base is put on top of it", async () => {
  const { git, remote, project, ops } = await setup();
  const other = await git.clone(remote);
  await git.checkout(project, "feat", true);
  await git.commit(project, { "f.txt": "f" }, "feature");
  const moved = await git.commit(other, { "b.txt": "b" }, "base moved");
  await git.pushBranch(other, "main");
  assert.deepEqual(await ops.git.rebase(project, "main"), { ok: true, onto: moved, detail: "Successfully rebased" });
});

test("rebase: a base that cannot be fetched stops the step", async () => {
  const { project, ops } = await setup();
  await assert.rejects(ops.git.rebase(project, "no-such-branch"), /fetch failed: .*no-such-branch/);
});

test("push: the branch lands on the remote; a remote that moved refuses it and the step fails, nothing is overwritten", async () => {
  const { git, remote, project, ops } = await setup();
  await git.checkout(project, "feat", true);
  await git.commit(project, { "f.txt": "1" }, "one");
  assert.match((await ops.git.push(project, "feat")).log, /feat/);
  const other = await git.clone(remote);
  await git.checkout(other, "feat", false);
  const theirs = await git.commit(other, { "g.txt": "g" }, "theirs");
  await ops.git.push(other, "feat");
  await git.commit(project, { "f.txt": "2" }, "two");
  await assert.rejects(ops.git.push(project, "feat"), /push failed: .*rejected/);
  assert.equal(await git.remoteHead(remote, "feat"), theirs);
});

test("verify: a dirty tree and a branch with no commits are refused before the command runs", async () => {
  const { git, project, ops } = await setup();
  const none = await ops.git.verify(project, "main", "make verify");
  assert.deepEqual([none.ok, none.reason], [false, "no commits on the branch"]);
  await git.checkout(project, "feat", true);
  await git.commit(project, { "f.txt": "1" }, "one");
  await git.writeUntracked(project, "scratch.txt", "x");
  const dirty = await ops.git.verify(project, "main", "make verify");
  assert.deepEqual([dirty.ok, dirty.reason], [false, "uncommitted changes"]);
  const outside = await ops.git.verify(await git.plainDir(), "main", "make verify");
  assert.equal(outside.reason, "not a git worktree");
});

test("cleanup: the run's worktrees and branches under the prefix go, other tasks' stay", async () => {
  const { git, project, ops } = await setup();
  const dirs: Record<string, string> = {};
  for (const branch of ["cf/T-1-a", "cf/T-1-a--retry", "cf/T-2-b"]) {
    dirs[branch] = await git.newDir();
    assert.deepEqual(await git.addWorktree({ project, dir: dirs[branch]!, baseRef: "main", branch }), { ok: true });
  }
  await ops.git.cleanup({ project, runId: "run:x", branchPrefix: "refs/heads/cf/T-1-a--" });
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), ["cf/T-1-a", "cf/T-2-b"]);
  await ops.git.cleanup({ project, runId: "run:x", branchPrefix: "refs/heads/cf/T-1-a" });
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), ["cf/T-2-b"]);
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project, dirs["cf/T-2-b"]]);
  await ops.git.cleanup({ project, runId: "run:x", branchPrefix: null });
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), ["cf/T-2-b"]);
});
