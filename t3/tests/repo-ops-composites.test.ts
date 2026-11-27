// What the cf pipeline sees of repo-ops beyond the git scenarios of repo-ops-git.test.ts: the result of a verify,
// e2e and live-test run, the revert PR made with git, what cleanup removes, and the step that stops when a piece
// of git or the host refuses. Over the fakes of git, shell, GitHub and host; shell commands are scripted programs.
import assert from "node:assert/strict";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import type { GitPort } from "../workflows/lib/ports/git.ts";
import type { HostPort } from "../workflows/lib/ports/host.ts";
import type { PrView } from "../workflows/lib/ports/github.ts";
import type { ShellPort, ShellRun } from "../workflows/lib/ports/shell.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { FakeClock } from "./fakes/engine.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { FakeHost } from "./fakes/host.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);

type Program = (run: ShellRun) => { readonly exitCode: number; readonly output: string; readonly runsMinutes?: number };

// The shell port without a real working directory: the worktrees of the fake git are not on disk.
class ScriptedShell implements ShellPort {
  readonly ran: { readonly command: string; readonly run: ShellRun }[] = [];
  private readonly programs = new Map<string, Program>();

  teach(command: string, program: Program): void {
    this.programs.set(command, program);
  }

  async runConfigured(command: string, run: ShellRun): ReturnType<ShellPort["runConfigured"]> {
    this.ran.push({ command, run });
    const program = this.programs.get(command);
    if (program === undefined) throw new Error(`ScriptedShell does not know the command "${command}": teach it`);
    const done = program(run);
    return policy.settleRun({ exitCode: done.exitCode, isTimedOut: (done.runsMinutes ?? 0) > run.timeoutMinutes, output: done.output }, policy.liveTail);
  }
}

// A port that behaves as `port` except for the named members.
const overriding = <T extends object>(port: T, overrides: Partial<T>): T =>
  new Proxy(port, {
    get: (target, key) => {
      if (key in overrides) return overrides[key as keyof T];
      const member = target[key as keyof T];
      return typeof member === "function" ? member.bind(target) : member;
    },
  });

const refuses = (reason: string) => async () => ({ ok: false as const, reason });

const setup = async (options: { readonly tempDir?: string; readonly now?: () => number } = {}) => {
  const git = new FakeGit();
  const remote = await git.createRemote({ "a.txt": "base", "b.txt": "base" });
  const project = await git.clone(remote);
  const host = new FakeHost();
  const shell = new ScriptedShell();
  const github = new FakeGitHub(new FakeClock());
  const base = (await git.resolveRef(project, "HEAD")) ?? "";
  const tempDir = options.tempDir ?? makeTempDir("cf-composites-");
  const build = (parts: { git?: GitPort; host?: HostPort } = {}) =>
    createRepoOps({ policy, git: parts.git ?? git, host: parts.host ?? host, shell, github, ...options, tempDir });
  return { git, remote, project, host, shell, github, base, tempDir, ops: build().git, build };
};

const branchWithCommit = async (git: FakeGit, project: string): Promise<string> => {
  await git.checkout(project, "feat", true);
  return git.commit(project, { "f.txt": "1" }, "one");
};

// ---------- rebase ----------

test("rebase: a rebase that fails for another reason than a conflict reports git's message and the base it tried", async () => {
  const { git, project, base, build } = await setup();
  const failing = overriding<GitPort>(git, { rebaseOnto: async () => ({ status: "failed", onto: base, reason: "fatal: cannot rebase: you have unstaged changes" }) });
  assert.deepEqual(await build({ git: failing }).git.rebase(project, "main"), {
    ok: false, onto: base, detail: "fatal: cannot rebase: you have unstaged changes",
  });
});

test("rebase: every conflicting file is named, one per line", async () => {
  const { git, remote, project, ops } = await setup();
  const other = await git.clone(remote);
  await git.checkout(project, "feat", true);
  await git.commit(project, { "a.txt": "mine", "b.txt": "mine" }, "mine");
  await git.commit(other, { "a.txt": "theirs", "b.txt": "theirs" }, "theirs");
  await git.pushBranch(other, "main");
  assert.equal((await ops.rebase(project, "main")).detail, "a.txt\nb.txt");
});

// ---------- verify ----------

test("verify: a branch with commits and a clean tree runs the command in the worktree and reports its result with the head", async () => {
  const { git, project, shell, ops } = await setup();
  const head = await branchWithCommit(git, project);
  shell.teach("make verify", () => ({ exitCode: 0, output: "all green" }));
  assert.deepEqual(await ops.verify(project, "main", "make verify"), { ok: true, reason: "verify passed", tail: "all green", head });
  assert.deepEqual(shell.ran.map((r) => r.run.cwd), [project]);
});

test("verify: a failing command and one that runs past the time limit are reported as such", async () => {
  const { git, project, shell, ops } = await setup();
  const head = await branchWithCommit(git, project);
  shell.teach("make verify", () => ({ exitCode: 2, output: "lint error" }));
  assert.deepEqual(await ops.verify(project, "main", "make verify"), { ok: false, reason: "verify exit 2", tail: "lint error", head });
  shell.teach("make verify", () => ({ exitCode: 0, output: "slow", runsMinutes: 46 }));
  assert.equal((await ops.verify(project, "main", "make verify")).reason, "verify timed out");
  shell.teach("make verify", () => ({ exitCode: 0, output: "almost slow", runsMinutes: 44 }));
  assert.equal((await ops.verify(project, "main", "make verify")).reason, "verify passed");
});

test("verify: a refusal says why, carries the head it saw and never runs the command", async () => {
  const { git, project, shell, base, ops } = await setup();
  assert.deepEqual(await ops.verify(project, "main", "make verify"), { ok: false, reason: "no commits on the branch", head: base, tail: "" });
  const head = await branchWithCommit(git, project);
  await git.writeUntracked(project, "scratch.txt", "x");
  assert.deepEqual(await ops.verify(project, "main", "make verify"), { ok: false, reason: "uncommitted changes", head, tail: "?? scratch.txt" });
  const outside = await git.plainDir();
  assert.deepEqual(await ops.verify(outside, "main", "make verify"), {
    ok: false, reason: "not a git worktree", head: "", tail: `fatal: not a git repository: ${outside}`,
  });
  assert.deepEqual(shell.ran, []);
});

// ---------- e2e ----------

test("e2e: the configured command runs in the worktree and its result carries the head", async () => {
  const { git, project, shell, ops } = await setup();
  const head = await branchWithCommit(git, project);
  shell.teach("make e2e", () => ({ exitCode: 1, output: "1 scenario failed" }));
  assert.deepEqual(await ops.e2e(project, "make e2e"), { ok: false, reason: "e2e exit 1", tail: "1 scenario failed", head });
  assert.deepEqual(shell.ran.map((r) => r.run.cwd), [project]);
  shell.teach("make e2e", () => ({ exitCode: 0, output: "", runsMinutes: 61 }));
  assert.equal((await ops.e2e(project, "make e2e")).reason, "e2e timed out");
  shell.teach("make e2e", () => ({ exitCode: 0, output: "", runsMinutes: 59 }));
  assert.equal((await ops.e2e(project, "make e2e")).reason, "e2e passed");
});

test("e2e: a repo without an e2e command passes", async () => {
  const { git, project, shell, ops } = await setup();
  const head = await branchWithCommit(git, project);
  shell.teach("true", () => ({ exitCode: 0, output: "" }));
  assert.deepEqual(await ops.e2e(project, null), { ok: true, reason: "e2e passed", tail: "", head });
});

test("e2e: outside a repository the head is empty", async () => {
  const { git, shell, ops } = await setup();
  shell.teach("make e2e", () => ({ exitCode: 0, output: "" }));
  assert.equal((await ops.e2e(await git.plainDir(), "make e2e")).head, "");
});

// ---------- push ----------

test("push: the result names the time of the push and the end of git's output", async () => {
  const { git, project, ops } = await setup({ now: () => Date.UTC(2026, 10, 27, 9, 30) });
  await branchWithCommit(git, project);
  assert.deepEqual(await ops.push(project, "feat"), { at: "2026-11-27T09:30:00.000Z", log: "HEAD -> feat" });
});

// ---------- the live test ----------

const liveArgs = (project: string, command = "make live") => ({ project, baseRef: "main", runId: "run:live1", command, timeoutMinutes: 15 });

test("live: the command runs in a fresh worktree of the base, which is gone afterwards; ok carries the base head and the output", async () => {
  const { git, project, shell, base, ops } = await setup({ tempDir: "/work" });
  const seen: string[] = [];
  shell.teach("make live", (run) => {
    seen.push(run.cwd);
    return { exitCode: 0, output: "deployed" };
  });
  assert.deepEqual(await ops.live(liveArgs(project)), { ok: true, head: base, tail: "deployed" });
  assert.deepEqual(seen, ["/work/cf-live-runlive1"]);
  assert.deepEqual(shell.ran.map((r) => r.run.timeoutMinutes), [15]);
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project]);
});

test("live: the worktree is made directly under the configured temporary directory", async () => {
  const { tempDir, project, shell, ops } = await setup();
  shell.teach("make live", () => ({ exitCode: 0, output: "" }));
  await ops.live(liveArgs(project));
  assert.deepEqual(shell.ran.map((r) => r.run.cwd), [`${tempDir}/cf-live-runlive1`]);
});

test("live: a failing command is a failed live test, and the worktree is still removed", async () => {
  const { git, project, shell, base, ops } = await setup();
  shell.teach("make live", () => ({ exitCode: 3, output: "smoke test failed" }));
  assert.deepEqual(await ops.live(liveArgs(project)), { ok: false, head: base, tail: "smoke test failed" });
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project]);
});

test("live: a replay after a restart that left the worktree behind starts from a clean one", async () => {
  const { git, host, project, shell, ops } = await setup({ tempDir: "/work" });
  shell.teach("make live", () => ({ exitCode: 0, output: "" }));
  assert.deepEqual(await git.addWorktree({ project, dir: "/work/cf-live-runlive1", baseRef: "main", branch: null }), { ok: true });
  host.writeFile("/work/cf-live-runlive1/stale.txt", "left over");
  assert.equal((await ops.live(liveArgs(project))).ok, true);
  assert.equal(host.pathExists("/work/cf-live-runlive1"), false);
});

test("live: a base that cannot be fetched or a worktree that cannot be made stops the step before the command", async () => {
  const { git, project, shell, build } = await setup();
  await assert.rejects(build().git.live({ ...liveArgs(project), baseRef: "gone" }), /^Error: fetch failed: .*gone/);
  const noWorktree = overriding<GitPort>(git, { addWorktree: refuses("fatal: disk full") });
  await assert.rejects(build({ git: noWorktree }).git.live(liveArgs(project)), /^Error: worktree add failed: fatal: disk full/);
  assert.deepEqual(shell.ran, []);
});

test("live: a directory that cannot be removed stops the step and says which", async () => {
  const { host, project, build } = await setup({ tempDir: "/work" });
  const stuck = overriding<HostPort>(host, { removeTree: () => ({ ok: false, reason: "permission denied" }) });
  await assert.rejects(build({ host: stuck }).git.live(liveArgs(project)), /^Error: remove \/work\/cf-live-runlive1 failed: permission denied/);
});

// ---------- red check: what stops it ----------

const redSetup = async () => {
  const s = await setup({ tempDir: "/work" });
  await s.git.checkout(s.project, "feat", true);
  await s.git.commit(s.project, { "t3/tests/new.test.ts": "new test" }, "test");
  s.shell.teach("node --test 't3/tests/new.test.ts'", () => ({ exitCode: 1, output: "AssertionError" }));
  const args = { worktree: s.project, project: s.project, baseRef: "main", runId: "run:red1", testCommand: null };
  return { ...s, args };
};

test("redCheck: a branch with no test file does not need the base, so an unreachable base does not stop it", async () => {
  const { git, project, build } = await setup({ tempDir: "/work" });
  await git.checkout(project, "feat", true);
  await git.commit(project, { "lib.ts": "fixed" }, "no tests");
  const unreachable = overriding<GitPort>(git, { fetchBase: refuses("fatal: unable to access origin") });
  assert.deepEqual(await build({ git: unreachable }).git.redCheck({ worktree: project, project, baseRef: "main", runId: "run:red1", testCommand: null }), { files: [] });
});

test("redCheck: a test file that cannot be read from the branch stops the step and the base worktree is removed", async () => {
  const { git, host, args, build } = await redSetup();
  const unreadable = overriding<GitPort>(git, { showFile: refuses("fatal: bad object") });
  await assert.rejects(build({ git: unreadable }).git.redCheck(args), /^Error: read t3\/tests\/new.test.ts failed: fatal: bad object/);
  assert.equal(host.pathExists("/work/cf-red-runred1"), false);
  assert.deepEqual((await git.listWorktrees(args.project)).map((w) => w.path), [args.project]);
});

test("redCheck: a test file that cannot be written into the base worktree stops the step", async () => {
  const { host, args, build } = await redSetup();
  const readOnly = overriding<HostPort>(host, { writeFile: () => ({ ok: false, reason: "read-only file system" }) });
  await assert.rejects(build({ host: readOnly }).git.redCheck(args), /^Error: write t3\/tests\/new.test.ts failed: read-only file system/);
});

// ---------- the revert PR made with git ----------

const MERGED_VIEW: PrView = {
  url: "https://github.com/acme/app/pull/7", state: "merged", isDraft: false, mergeability: "mergeable", mergeStatus: "clean",
  mergeCommit: null, checks: [], reviews: [], comments: [],
};
const revertSetup = async (mergeCommit: string | null = null) => {
  const s = await setup({ tempDir: "/work" });
  const other = await s.git.clone(s.remote);
  const merged = await s.git.commit(other, { "f.txt": "feature" }, "feature (#7)");
  await s.git.pushBranch(other, "main");
  s.github.seed({ ...MERGED_VIEW, mergeCommit: mergeCommit ?? merged });
  const args = { project: s.project, baseRef: "main", runId: "run:rev1", prUrl: MERGED_VIEW.url, id: "T-9", title: "Add f" };
  return { ...s, other, merged, args };
};

test("revertByGit: the merge commit is reverted on cf/<id>-revert, pushed, and a ready PR is opened; the worktree and local branch go", async () => {
  const { git, github, project, args, ops } = await revertSetup();
  const url = await ops.revertByGit(args);
  const made = github.reverts();
  assert.deepEqual(made.map((p) => [p.url, p.head, p.title, p.body, p.state]), [[
    url, "cf/T-9-revert", "Revert T-9: Add f",
    `Reverts ${MERGED_VIEW.url} (code-factory live test failed after the merge).`, "open",
  ]]);
  assert.equal((await git.showFile(project, "origin/cf/T-9-revert", "f.txt")).ok, false, "the feature file is reverted on the pushed branch");
  assert.equal((await git.showFile(project, "origin/cf/T-9-revert", "a.txt")).ok, true);
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project]);
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), []);
});

test("revertByGit: asked again after it made the PR, it returns that PR and opens no second one", async () => {
  const { github, args, ops } = await revertSetup();
  const first = await ops.revertByGit(args);
  assert.equal(await ops.revertByGit(args), first);
  assert.equal(github.reverts().length, 1);
});

test("revertByGit: a PR that already exists for the branch is returned as it is", async () => {
  const { github, args, ops } = await revertSetup();
  const existing = github.newPr("cf/T-9-revert", "Revert T-9: Add f", "", true, "open");
  assert.equal(await ops.revertByGit(args), existing.url);
  assert.equal(github.prs.length, 2);
});

test("revertByGit: a GitHub that cannot say whether the PR exists stops the step with its message", async () => {
  const { github, args, ops } = await revertSetup();
  github.lookupFailure = "rate limit exceeded";
  await assert.rejects(ops.revertByGit(args), /^Error: gh pr view failed \(exit 1\): rate limit exceeded/);
});

test("revertByGit: a merged PR that cannot be read or has no merge commit stops the step", async () => {
  const { github, args, ops } = await revertSetup();
  await assert.rejects(ops.revertByGit({ ...args, prUrl: "https://github.com/acme/app/pull/99" }), /^Error: revert: pull request not found/);
  const none = await revertSetup();
  none.github.seed({ ...MERGED_VIEW, url: "https://github.com/acme/app/pull/8", mergeCommit: null });
  await assert.rejects(none.ops.revertByGit({ ...none.args, prUrl: "https://github.com/acme/app/pull/8" }), /^Error: revert: the PR has no merge commit/);
  const notSha = await revertSetup("abc123");
  await assert.rejects(notSha.ops.revertByGit(notSha.args), /^Error: revert: the PR has no merge commit/);
  assert.deepEqual(github.reverts(), []);
});

test("revertByGit: a commit that no longer reverts cleanly stops the step before anything is pushed", async () => {
  const { git, other, remote, args, ops } = await revertSetup();
  await git.commit(other, { "f.txt": "changed again" }, "later change");
  await git.pushBranch(other, "main");
  await assert.rejects(ops.revertByGit(args), /^Error: git revert failed: .*conflict in f.txt/);
  assert.equal(await git.remoteHead(remote, "cf/T-9-revert"), null);
});

test("revertByGit: a refused push stops the step and opens no PR", async () => {
  const { git, github, args, build } = await revertSetup();
  const refused = overriding<GitPort>(git, { pushWithLease: async () => ({ status: "rejected", reason: "! [rejected] stale info" }) });
  await assert.rejects(build({ git: refused }).git.revertByGit(args), /^Error: push failed: ! \[rejected\] stale info/);
  assert.deepEqual(github.reverts(), []);
});

test("revertByGit: a PR that cannot be created stops the step with GitHub's message", async () => {
  const { github, args, ops } = await revertSetup();
  github.isRevertByGitBroken = true;
  await assert.rejects(ops.revertByGit(args), /^Error: gh pr create failed \(exit 1\): could not create the pull request/);
});

test("revertByGit: a replay after a failed attempt left its worktree behind starts again from a clean one", async () => {
  const { git, github, project, args, build } = await revertSetup();
  github.isRevertByGitBroken = true;
  await assert.rejects(build().git.revertByGit(args));
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project, "/work/cf-live-runrev1-revert"], "the failed attempt left the worktree");
  github.isRevertByGitBroken = false;
  const url = await build().git.revertByGit(args);
  assert.deepEqual(github.reverts().map((p) => p.url), [url]);
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project]);
});

// ---------- cleanup ----------

test("cleanup: the live-test, revert and red-check worktrees of the run go, those of another run stay", async () => {
  const { git, project, ops } = await setup({ tempDir: "/work" });
  const dirs = ["/work/cf-live-runx", "/work/cf-live-runx-revert", "/work/cf-red-runx", "/work/cf-live-runy"];
  for (const dir of dirs) assert.deepEqual(await git.addWorktree({ project, dir, baseRef: "main", branch: null }), { ok: true });
  await ops.cleanup({ project, runId: "run:x", branchPrefix: null });
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project, "/work/cf-live-runy"]);
});

test("cleanup: a directory that cannot be removed stops it and says which", async () => {
  const { host, project, build } = await setup({ tempDir: "/work" });
  const stuck = overriding<HostPort>(host, { removeTree: () => ({ ok: false, reason: "busy" }) });
  await assert.rejects(build({ host: stuck }).git.cleanup({ project, runId: "run:x", branchPrefix: null }), /^Error: remove \/work\/cf-live-runx failed: busy/);
});

test("cleanup: without a branch prefix no branch is touched, whatever git lists", async () => {
  const { git, project, build } = await setup({ tempDir: "/work" });
  await git.checkout(project, "cf/T-2-b", true);
  await git.checkout(project, "main", false);
  const listsEverything = overriding<GitPort>(git, { listBranches: (p) => git.listBranches(p, "refs/heads/") });
  await build({ git: listsEverything }).git.cleanup({ project, runId: "run:x", branchPrefix: null });
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), ["cf/T-2-b"]);
});

test("cleanup: a worktree without a branch (detached) is left alone while the prefix is cleaned", async () => {
  const { git, project, ops } = await setup({ tempDir: "/work" });
  assert.deepEqual(await git.addWorktree({ project, dir: "/work/detached", baseRef: "main", branch: null }), { ok: true });
  assert.deepEqual(await git.addWorktree({ project, dir: "/work/mine", baseRef: "main", branch: "cf/T-1-a" }), { ok: true });
  await ops.cleanup({ project, runId: "run:x", branchPrefix: "refs/heads/cf/T-1" });
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project, "/work/detached"]);
  assert.deepEqual(await git.listBranches(project, "refs/heads/cf/"), []);
});
