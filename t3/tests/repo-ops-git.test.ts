// What the cf pipeline sees of git through repo-ops, on the fake git (its behaviour is pinned by the git contract):
// a conflict, a refused push, a dirty tree and the cleanup of a run's worktrees and branches.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import type { PrView } from "../workflows/lib/ports/github.ts";
import { createHost, type HostPort } from "../workflows/lib/ports/host.ts";
import { createRepoOps } from "../workflows/lib/repo-ops.ts";
import { FakeClock } from "./fakes/engine.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { FakeShell } from "./fakes/shell.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

const host = createHost({ log: () => {} });
after(removeTempDirs);

const setup = async () => {
  const git = new FakeGit();
  const remote = await git.createRemote({ "a.txt": "base" });
  const project = await git.clone(remote);
  const tempDir = makeTempDir("cf-ops-test-");
  const ops = createRepoOps({ policy, git, shell: new FakeShell(), github: new FakeGitHub(new FakeClock()), host, tempDir });
  return { git, remote, project, tempDir, ops };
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

// ---------- the red check: the branch's test files on the base's code ----------

const redSetup = async () => {
  const git = new FakeGit();
  const remote = await git.createRemote({ "lib.ts": "base lib", "t3/tests/old.test.ts": "old", "t3/tests/gone.test.ts": "gone" });
  const project = await git.clone(remote);
  const tempDir = makeTempDir("cf-redtest-tmp-");
  const shell = new FakeShell();
  const ops = createRepoOps({ policy, git, shell, tempDir, github: new FakeGitHub(new FakeClock()), host });
  await git.checkout(project, "feat", true);
  return { git, project, tempDir, shell, ops };
};
const redArgs = (project: string) => ({ worktree: project, project, baseRef: "main", runId: "run:red1", testCommand: null });

test("redCheck: each added or changed test file runs alone, in a worktree of the base, with the branch's content", async () => {
  const { git, project, tempDir, shell, ops } = await redSetup();
  const seen: string[] = [];
  const runsOnBase = (name: string, exitCode: number, output = ""): void => shell.teach(`node --test '${name}'`, ({ cwd }) => {
    seen.push(`${name}=${readFileSync(`${cwd}/${name}`, "utf8")}`);
    return { exitCode, output };
  });
  runsOnBase("t3/tests/new.test.ts", 1, "AssertionError");
  runsOnBase("t3/tests/old.test.ts", 0);
  shell.teach("uv run pytest 'tests/test_x.py'", () => ({ exitCode: 1, output: "ModuleNotFoundError: No module named 'x'" }));
  await git.commit(project, {
    "lib.ts": "fixed lib", "t3/tests/new.test.ts": "new test", "t3/tests/old.test.ts": "old, changed", "t3/tests/gone.test.ts": null,
    "tests/test_x.py": "py", "t3/tests/fakes/helper.ts": "helper", "a/b.spec.ts": "spec",
  }, "fix with tests");
  const result = await ops.git.redCheck(redArgs(project));
  assert.deepEqual(result.files, [
    { path: "a/b.spec.ts", isNew: true, outcome: "unrunnable" },
    { path: "t3/tests/new.test.ts", isNew: true, outcome: "fails" },
    { path: "t3/tests/old.test.ts", isNew: false, outcome: "passes" },
    { path: "tests/test_x.py", isNew: true, outcome: "errors" },
  ]);
  assert.deepEqual(seen, [
    "t3/tests/new.test.ts=new test",
    "t3/tests/old.test.ts=old, changed",
  ]);
  assert.deepEqual(readdirSync(tempDir), [], "the temporary worktree is gone again");
  assert.deepEqual((await git.listWorktrees(project)).map((w) => w.path), [project]);
});

test("redCheck: a configured test command runs every changed test file", async () => {
  const { git, project, shell, ops } = await redSetup();
  shell.teach("vitest run 'a/b.spec.ts'", () => ({ exitCode: 1, output: "1 failed" }));
  await git.commit(project, { "a/b.spec.ts": "spec" }, "spec");
  const result = await ops.git.redCheck({ ...redArgs(project), testCommand: "vitest run {{file}}" });
  assert.deepEqual(result.files, [{ path: "a/b.spec.ts", isNew: true, outcome: "fails" }]);
});

// A real directory is the branch worktree (the node_modules link is a filesystem fact); the fake adopts it as a clone.
// `projectDir` is where the npm project lives in the repo: "." (the root) or "t3".
type Installed = {
  readonly projectDir?: string;
  readonly lockfileOnBase?: string | null;
  readonly lockfileOnBranch?: string | null;
  readonly installedOnBranch?: boolean;
};
const redWithInstalledDependency = async (o: Installed, host_: HostPort = host) => {
  const { projectDir = "t3", lockfileOnBase = "lock 1", lockfileOnBranch = "lock 1", installedOnBranch = true } = o;
  const at = (path: string): string => (projectDir === "." ? path : `${projectDir}/${path}`);
  const git = FakeGit.forScenario("a".repeat(40), "main");
  const project = makeTempDir("cf-redtest-branch-");
  const tempDir = makeTempDir("cf-redtest-tmp-");
  const shell = new FakeShell();
  const ops = createRepoOps({ policy, git, shell, tempDir, github: new FakeGitHub(new FakeClock()), host: host_ });
  await git.commit(project, {
    ...(lockfileOnBase === null ? {} : { [at("package-lock.json")]: lockfileOnBase }),
  }, "the base");
  await git.pushBranch(project, "main");
  await git.checkout(project, "feat", true);
  await git.commit(project, { [at("tests/new.test.ts")]: "uses fast-check", ...(lockfileOnBranch === null ? {} : { [at("package-lock.json")]: lockfileOnBranch }) }, "test");
  if (installedOnBranch) {
    mkdirSync(`${project}/${at("node_modules/fast-check")}`, { recursive: true });
    writeFileSync(`${project}/${at("node_modules/fast-check/package.json")}`, "{}");
  }
  const file = at("tests/new.test.ts");
  shell.teach(`node --test '${file}'`, ({ cwd }) => ({
    exitCode: 1,
    output: existsSync(`${cwd}/${at("node_modules/fast-check/package.json")}`) ? "AssertionError"
      : readdirSync(`${cwd}/${projectDir}`).includes("node_modules") ? "dangling link" : "Cannot find package 'fast-check' imported from x",
  }));
  return { project, tempDir, ops, file };
};

test("redCheck: the branch's node_modules is shared with the base worktree when the lockfile is equal", async () => {
  const { project, tempDir, ops } = await redWithInstalledDependency({});
  const result = await ops.git.redCheck(redArgs(project));
  assert.deepEqual(result.files, [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "fails" }]);
  assert.deepEqual(readdirSync(tempDir), []);
  assert.equal(existsSync(`${project}/t3/node_modules/fast-check/package.json`), true, "the branch's install survives");
  const again = await ops.git.redCheck(redArgs(project));
  assert.equal(again.files[0]?.outcome, "fails", "a replay links again");
});

test("redCheck: the root project's node_modules is shared too, by the lockfile at the repo root", async () => {
  const { project, ops, file } = await redWithInstalledDependency({ projectDir: "." });
  const result = await ops.git.redCheck(redArgs(project));
  assert.deepEqual(result.files, [{ path: file, isNew: true, outcome: "fails" }]);
});

test("redCheck: with a different lockfile nothing is linked and the missing package is not red", async () => {
  const { project, ops } = await redWithInstalledDependency({ lockfileOnBranch: "lock 2" });
  const result = await ops.git.redCheck(redArgs(project));
  assert.deepEqual(result.files, [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "missing-dependency" }]);
});

test("redCheck: with no lockfile on either side nothing is linked", async () => {
  const { project, ops } = await redWithInstalledDependency({ lockfileOnBase: null, lockfileOnBranch: null });
  assert.equal((await ops.git.redCheck(redArgs(project))).files[0]?.outcome, "missing-dependency");
});

test("redCheck: with no install on the branch there is nothing to link", async () => {
  const { project, ops } = await redWithInstalledDependency({ installedOnBranch: false });
  assert.equal((await ops.git.redCheck(redArgs(project))).files[0]?.outcome, "missing-dependency");
});

test("redCheck: a base worktree that already has a node_modules is not linked over", async () => {
  const hasInstall: HostPort = {
    ...host,
    pathExists: (path) => path.endsWith("/t3/node_modules") && path.includes("cf-red-runred1") ? true : host.pathExists(path),
    linkDir: () => ({ ok: false, reason: "File exists" }),
  };
  const { project, ops } = await redWithInstalledDependency({}, hasInstall);
  assert.equal((await ops.git.redCheck(redArgs(project))).files[0]?.outcome, "missing-dependency");
});

test("redCheck: a link that cannot be made stops the step and says which", async () => {
  const noLinks: HostPort = { ...host, linkDir: () => ({ ok: false, reason: "operation not permitted" }) };
  const { project, ops } = await redWithInstalledDependency({}, noLinks);
  await assert.rejects(ops.git.redCheck(redArgs(project)), /^Error: link t3\/node_modules failed: operation not permitted/);
});

test("redCheck: no test file on the branch runs nothing and makes no worktree", async () => {
  const { git, project, tempDir, shell, ops } = await redSetup();
  await git.commit(project, { "lib.ts": "fixed", "t3/tests/gone.test.ts": null }, "no test added");
  assert.deepEqual(await ops.git.redCheck(redArgs(project)), { files: [] });
  assert.deepEqual(shell.calls, []);
  assert.deepEqual(readdirSync(tempDir), []);
});

test("redCheck: a replay after a restart that left the directory behind runs again from a clean worktree", async () => {
  const { git, project, tempDir, shell, ops } = await redSetup();
  shell.teach("node --test 't3/tests/new.test.ts'", () => ({ exitCode: 1, output: "AssertionError" }));
  await git.commit(project, { "t3/tests/new.test.ts": "new" }, "test");
  assert.deepEqual(await git.addWorktree({ project, dir: `${tempDir}/cf-red-runred1`, baseRef: "main", branch: null }), { ok: true });
  const result = await ops.git.redCheck(redArgs(project));
  assert.equal(result.files[0]?.outcome, "fails");
  assert.equal(existsSync(`${tempDir}/cf-red-runred1`), false);
});

test("redCheck: a worktree that is not a repository stops the step", async () => {
  const { git, ops } = await redSetup();
  await assert.rejects(ops.git.redCheck({ ...redArgs(await git.plainDir()), project: "/x" }), /changed files failed/);
});

// ---------- the guard: a run directory is only ever a named child of tempDir ----------

const MERGED_VIEW: PrView = {
  url: "https://github.com/acme/app/pull/7", state: "merged", isDraft: false, mergeability: "mergeable", mergeStatus: "clean",
  mergeCommit: null, checks: [], reviews: [], comments: [],
};

// A mutant of liveDirName / redDirName made the directory `<tempDir>/`; the real host would then remove tempDir.
const guardSetup = async (emptied: ReadonlyArray<"live" | "red">) => {
  const names = {
    ...(emptied.includes("live") ? { liveDirName: (): string => "" } : {}),
    ...(emptied.includes("red") ? { redDirName: (): string => "" } : {}),
  };
  const git = new FakeGit();
  const remote = await git.createRemote({ "lib.ts": "base lib" });
  const project = await git.clone(remote);
  const other = await git.clone(remote);
  const merged = await git.commit(other, { "f.txt": "feature" }, "feature (#7)");
  await git.pushBranch(other, "main");
  const github = new FakeGitHub(new FakeClock());
  github.seed({ ...MERGED_VIEW, mergeCommit: merged });
  await git.checkout(project, "feat", true);
  await git.commit(project, { "t3/tests/new.test.ts": "new test" }, "a test");
  const tempDir = makeTempDir("cf-guard-test-");
  const sentinel = join(tempDir, "sentinel.txt");
  writeFileSync(sentinel, "keep");
  const lines: string[] = [];
  const ops = createRepoOps({ policy: { ...policy, ...names }, git, shell: new FakeShell(), github, host, tempDir, log: (line) => lines.push(line) });
  const survives = (): void => assert.equal(readFileSync(sentinel, "utf8"), "keep");
  return { project, tempDir, lines, ops, survives };
};
const liveArgs = (project: string) => ({ project, baseRef: "main", runId: "run:x", command: "make live", timeoutMinutes: 1 });
const revertArgs = (project: string) => ({ project, baseRef: "main", runId: "run:x", prUrl: MERGED_VIEW.url, id: "T-9", title: "Add f" });
const cleanupArgs = (project: string) => ({ project, runId: "run:x", branchPrefix: null });

test("live and red directory names that come out empty: live, redCheck and cleanup refuse and tempDir and its contents stay", async () => {
  const { project, tempDir, lines, ops, survives } = await guardSetup(["live", "red"]);
  const refused = new RegExp(`refused to remove ${tempDir}/:`);
  await assert.rejects(ops.git.live(liveArgs(project)), refused);
  await assert.rejects(ops.git.redCheck(redArgs(project)), refused);
  await assert.rejects(ops.git.cleanup(cleanupArgs(project)), refused);
  survives();
  assert.equal(lines.length, 3, lines.join("\n"));
  assert.ok(lines.every((line) => line.includes(`${tempDir}/`)), lines.join("\n"));
});

test("a live directory name that comes out empty: live and cleanup refuse, revertByGit works in its own named child and tempDir stays", async () => {
  const { project, tempDir, lines, ops, survives } = await guardSetup(["live"]);
  const refused = new RegExp(`refused to remove ${tempDir}/:`);
  await assert.rejects(ops.git.live(liveArgs(project)), refused);
  await assert.rejects(ops.git.cleanup(cleanupArgs(project)), refused);
  assert.match(await ops.git.revertByGit(revertArgs(project)), /^https:\/\//);
  survives();
  assert.equal(lines.length, 2, lines.join("\n"));
  assert.deepEqual(readdirSync(tempDir), ["sentinel.txt"], "the revert worktree under tempDir is gone again");
});

test("a red directory name that comes out empty: redCheck refuses, and cleanup refuses at the red directory after the live ones went", async () => {
  const { project, tempDir, lines, ops, survives } = await guardSetup(["red"]);
  const refused = new RegExp(`refused to remove ${tempDir}/:`);
  await assert.rejects(ops.git.redCheck(redArgs(project)), refused);
  await assert.rejects(ops.git.cleanup(cleanupArgs(project)), refused);
  survives();
  assert.equal(lines.length, 2, lines.join("\n"));
});
