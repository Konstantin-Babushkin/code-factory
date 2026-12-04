// An in-memory git (cf-ports task 4): the GitPort over a tiny model of commits (a file tree, parents, a time),
// branches, remote-tracking refs, remotes and worktrees. It models what the contract
// (tests/contract/git.contract.ts) pins and nothing else: text files, whole-file three-way merges, first-parent
// rebases. The same contract runs on the real adapter, so a behaviour this fake has wrong fails there.
// The scene methods at the end build state the way a person would with git (clone, commit, push).
import type {
  ChangedFiles, CommitTimes, FileList, FileText, GitPort, GitStep, NewWorktree, PushResult, RebaseResult, WorkingTree, WorktreeEntry,
} from "../../workflows/lib/ports/git.ts";
import type { Files, GitScene } from "../contract/git.contract.ts";

type Tree = ReadonlyMap<string, string>;
type Commit = {
  readonly sha: string;
  readonly seq: number;
  readonly parents: ReadonlyArray<string>;
  readonly tree: Tree;
  readonly message: string;
  readonly time: number;
};
type Head = { readonly branch: string } | { readonly detached: string };
type Repo = { readonly remote: string | null; readonly heads: Map<string, string>; readonly tracking: Map<string, string> };
type Checkout = { readonly repo: Repo; head: Head; readonly untracked: Map<string, string>; readonly isMain: boolean };

const EMPTY_TREE: Tree = new Map();
const ok: GitStep = { ok: true };
const fail = (reason: string): { ok: false; reason: string } => ({ ok: false, reason });
const underPath = (file: string, path: string): boolean => path === "" || file === path || file.startsWith(`${path}/`);

export class FakeGit implements GitPort, GitScene {
  readonly port: GitPort = this;
  private readonly commits = new Map<string, Commit>();
  private readonly remotes = new Map<string, Map<string, string>>();
  private readonly checkouts = new Map<string, Checkout>();
  // Set by `forScenario`: a directory git has not been told about is a clone of this remote, so a scenario's
  // fixed worktree paths ("/worktrees/task") need no setup.
  private adoptFrom: string | null = null;
  private seq = 0;
  private clock = 1_700_000_000_000;
  private dirs = 0;
  // A scenario's seam: the next `addWorktreeAt` fails with this text (the disk is full, the directory cannot be made).
  addWorktreeAtFailure: string | null = null;

  // ---------- the commit graph ----------

  private makeCommit(parents: ReadonlyArray<string>, tree: Tree, message: string, time: number | undefined, sha?: string): Commit {
    this.seq += 1;
    const commit: Commit = {
      sha: sha ?? this.seq.toString(16).padStart(40, "0"), seq: this.seq, parents, tree, message,
      time: time ?? Math.floor((this.clock += 1000) / 1000),
    };
    this.commits.set(commit.sha, commit);
    return commit;
  }
  private commitAt(sha: string): Commit {
    const commit = this.commits.get(sha);
    if (!commit) throw new Error(`fake git: no commit ${sha}`);
    return commit;
  }
  private ancestors(sha: string): Set<string> {
    const seen = new Set<string>();
    const todo = [sha];
    for (let at = todo.pop(); at !== undefined; at = todo.pop()) {
      if (seen.has(at)) continue;
      seen.add(at);
      todo.push(...this.commitAt(at).parents);
    }
    return seen;
  }
  private mergeBase(a: string, b: string): string | null {
    const ofB = this.ancestors(b);
    const common = [...this.ancestors(a)].filter((s) => ofB.has(s)).map((s) => this.commitAt(s));
    return common.sort((x, y) => y.seq - x.seq)[0]?.sha ?? null;
  }
  private parentTree(commit: Commit): Tree {
    const parent = commit.parents[0];
    return parent === undefined ? EMPTY_TREE : this.commitAt(parent).tree;
  }
  private changedPaths(before: Tree, after: Tree): string[] {
    return [...new Set([...before.keys(), ...after.keys()])].filter((p) => before.get(p) !== after.get(p)).sort();
  }
  private withFiles(tree: Tree, files: Files): Tree {
    const next = new Map(tree);
    for (const [path, text] of Object.entries(files)) {
      if (text === null) next.delete(path);
      else next.set(path, text);
    }
    return next;
  }

  // ---------- checkouts and refs ----------

  private at(dir: string): Checkout | null {
    const known = this.checkouts.get(dir);
    if (known !== undefined || this.adoptFrom === null || dir.startsWith("/fake-git/")) return known ?? null;
    return this.cloneInto(this.adoptFrom, dir);
  }
  private headSha(co: Checkout): string | null {
    return "detached" in co.head ? co.head.detached : co.repo.heads.get(co.head.branch) ?? null;
  }
  private moveHead(co: Checkout, sha: string): void {
    if ("detached" in co.head) co.head = { detached: sha };
    else co.repo.heads.set(co.head.branch, sha);
  }
  private refSha(co: Checkout, ref: string): string | null {
    if (ref === "HEAD") return this.headSha(co);
    if (ref.startsWith("origin/")) return co.repo.tracking.get(ref.slice("origin/".length)) ?? null;
    if (this.commits.has(ref)) return ref;
    return co.repo.heads.get(ref) ?? null;
  }
  private branchCheckedOutAt(repo: Repo, branch: string): string | null {
    for (const [dir, co] of this.checkouts) if (co.repo === repo && "branch" in co.head && co.head.branch === branch) return dir;
    return null;
  }

  // ---------- GitPort ----------

  async fetchBase(dir: string, baseRef: string): Promise<GitStep> {
    const co = this.at(dir);
    if (co === null) return fail(`fatal: not a git repository: ${dir}`);
    const heads = co.repo.remote === null ? undefined : this.remotes.get(co.repo.remote);
    if (heads === undefined) return fail("fatal: 'origin' does not appear to be a git repository");
    if (this.lagging !== null && this.lagging.baseRef === baseRef) {
      if (this.lagging.fetchesLeft > 0) {
        this.lagging.fetchesLeft--;
        co.repo.tracking.set(baseRef, this.lagging.staleSha);
        return ok;
      }
      this.lagging = null;
    }
    const sha = heads.get(baseRef);
    if (sha === undefined) return fail(`fatal: couldn't find remote ref ${baseRef}`);
    co.repo.tracking.set(baseRef, sha);
    return ok;
  }

  async resolveRef(dir: string, ref: string): Promise<string | null> {
    const co = this.at(dir);
    return co === null ? null : this.refSha(co, ref);
  }

  async workingTree(dir: string): Promise<WorkingTree> {
    const co = this.at(dir);
    if (co === null) return { status: "not-a-worktree", reason: `fatal: not a git repository: ${dir}` };
    if (co.untracked.size === 0) return { status: "clean" };
    return { status: "dirty", changes: [...co.untracked.keys()].map((p) => `?? ${p}`).join("\n") };
  }

  async commitsAhead(dir: string, ref: string): Promise<number | null> {
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    const base = co === null ? null : this.refSha(co, ref);
    if (head === null || base === null) return null;
    const known = this.ancestors(base);
    return [...this.ancestors(head)].filter((s) => !known.has(s)).length;
  }

  async commitsBehind(dir: string, from: string, to: string, paths: ReadonlyArray<string>): Promise<CommitTimes> {
    const co = this.at(dir);
    const start = co === null ? null : this.refSha(co, from);
    const end = co === null ? null : this.refSha(co, to);
    if (start === null || end === null) return fail(`fatal: bad revision '${from}..${to}'`);
    const known = this.ancestors(start);
    const touching = [...this.ancestors(end)].filter((s) => !known.has(s)).map((s) => this.commitAt(s))
      .filter((c) => this.changedPaths(this.parentTree(c), c.tree).some((f) => paths.some((p) => underPath(f, p))));
    return { ok: true, committedAt: touching.sort((a, b) => b.seq - a.seq).map((c) => c.time) };
  }

  async rebaseOnto(dir: string, baseRef: string): Promise<RebaseResult> {
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    const onto = co === null ? null : co.repo.tracking.get(baseRef) ?? null;
    if (co === null || head === null || onto === null) return { status: "failed", onto: onto ?? "", reason: `fatal: invalid upstream 'origin/${baseRef}'` };
    const base = this.mergeBase(head, onto);
    if (base === onto) return { status: "ok", onto, output: "Current branch is up to date." };
    if (base === head) {
      this.moveHead(co, onto);
      return { status: "ok", onto, output: "Fast-forwarded" };
    }
    const chain: Commit[] = [];
    for (let at = this.commitAt(head); at.sha !== base; at = this.commitAt(at.parents[0] as string)) {
      if (at.parents.length > 1) throw new Error("fake git: cannot rebase a merge commit");
      chain.unshift(at);
    }
    let tip = onto;
    let tree = this.commitAt(onto).tree;
    for (const picked of chain) {
      const before = this.parentTree(picked);
      const conflicts: string[] = [];
      const files: Record<string, string | null> = {};
      for (const path of this.changedPaths(before, picked.tree)) {
        const theirs = tree.get(path);
        if (theirs === before.get(path) || theirs === picked.tree.get(path)) files[path] = picked.tree.get(path) ?? null;
        else conflicts.push(path);
      }
      if (conflicts.length > 0) return { status: "conflict", onto, files: conflicts };
      tree = this.withFiles(tree, files);
      tip = this.makeCommit([tip], tree, picked.message, picked.time).sha;
    }
    this.moveHead(co, tip);
    return { status: "ok", onto, output: "Successfully rebased" };
  }

  async pushWithLease(dir: string, branch: string): Promise<PushResult> {
    const co = this.at(dir);
    const heads = co === null || co.repo.remote === null ? undefined : this.remotes.get(co.repo.remote);
    const head = co === null ? null : this.headSha(co);
    if (co === null || heads === undefined || head === null) return { status: "failed", reason: `fatal: cannot push from ${dir}` };
    const expected = co.repo.tracking.get(branch);
    if (expected !== undefined && heads.get(branch) !== expected) {
      return { status: "rejected", reason: `! [rejected] HEAD -> ${branch} (stale info)` };
    }
    heads.set(branch, head);
    co.repo.tracking.set(branch, head);
    return { status: "pushed", output: `HEAD -> ${branch}` };
  }

  async addWorktree({ project, dir, baseRef, branch }: NewWorktree): Promise<GitStep> {
    const co = this.at(project);
    const onto = co === null ? null : co.repo.tracking.get(baseRef) ?? null;
    if (co === null || onto === null) return fail(`fatal: invalid reference: origin/${baseRef}`);
    if (this.checkouts.has(dir)) return fail(`fatal: '${dir}' already exists`);
    if (branch !== null) {
      const elsewhere = this.branchCheckedOutAt(co.repo, branch);
      if (elsewhere !== null) return fail(`fatal: '${branch}' is already checked out at '${elsewhere}'`);
      co.repo.heads.set(branch, onto);
    }
    this.checkouts.set(dir, {
      repo: co.repo, head: branch === null ? { detached: onto } : { branch }, untracked: new Map(), isMain: false,
    });
    return ok;
  }

  async addWorktreeAt({ project, dir, commit }: { project: string; dir: string; commit: string }): Promise<GitStep> {
    const co = this.at(project);
    if (this.addWorktreeAtFailure !== null) return fail(this.addWorktreeAtFailure);
    if (co === null || !this.commits.has(commit)) return fail(`fatal: invalid reference: ${commit}`);
    if (this.checkouts.has(dir)) return fail(`fatal: '${dir}' already exists`);
    this.checkouts.set(dir, { repo: co.repo, head: { detached: commit }, untracked: new Map(), isMain: false });
    return ok;
  }

  async isAncestor(dir: string, ancestor: string, descendant: string): Promise<boolean | null> {
    if (this.at(dir) === null || !this.commits.has(ancestor) || !this.commits.has(descendant)) return null;
    return this.ancestors(descendant).has(ancestor);
  }

  async removeWorktree(project: string, dir: string): Promise<GitStep> {
    const co = this.checkouts.get(dir);
    if (co === undefined || co.isMain || co.repo !== this.at(project)?.repo) return fail(`fatal: '${dir}' is not a working tree`);
    this.checkouts.delete(dir);
    return ok;
  }

  async pruneWorktrees(): Promise<GitStep> {
    return ok;
  }

  async listWorktrees(project: string): Promise<ReadonlyArray<WorktreeEntry>> {
    const repo = this.at(project)?.repo;
    return [...this.checkouts].filter(([, co]) => co.repo === repo).sort(([, a], [, b]) => Number(b.isMain) - Number(a.isMain))
      .map(([path, co]) => ({ path, ref: "branch" in co.head ? `refs/heads/${co.head.branch}` : null }));
  }

  async listBranches(project: string, refPrefix: string): Promise<ReadonlyArray<string>> {
    const repo = this.at(project)?.repo;
    return repo === undefined ? [] : [...repo.heads.keys()].filter((b) => `refs/heads/${b}`.startsWith(refPrefix)).sort();
  }

  async deleteBranch(project: string, branch: string): Promise<GitStep> {
    const co = this.at(project);
    if (co === null || !co.repo.heads.has(branch)) return fail(`error: branch '${branch}' not found.`);
    const elsewhere = this.branchCheckedOutAt(co.repo, branch);
    if (elsewhere !== null) return fail(`error: Cannot delete branch '${branch}' checked out at '${elsewhere}'`);
    co.repo.heads.delete(branch);
    return ok;
  }

  async revertCommit(dir: string, sha: string): Promise<GitStep> {
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    const target = this.commits.get(sha);
    if (co === null || head === null || target === undefined) return fail(`fatal: bad revision '${sha}'`);
    const before = this.parentTree(target);
    const current = this.commitAt(head).tree;
    const files: Record<string, string | null> = {};
    for (const path of this.changedPaths(before, target.tree)) {
      if (current.get(path) !== target.tree.get(path)) return fail(`error: could not revert ${sha}: conflict in ${path}`);
      files[path] = before.get(path) ?? null;
    }
    this.moveHead(co, this.makeCommit([head], this.withFiles(current, files), `Revert "${target.message}"`, undefined).sha);
    return ok;
  }

  async changedFiles(dir: string, ref: string): Promise<ChangedFiles> {
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    const from = co === null ? null : this.refSha(co, ref);
    if (head === null || from === null) return fail(`fatal: bad revision '${ref}...HEAD'`);
    const base = this.mergeBase(from, head);
    const before = base === null ? EMPTY_TREE : this.commitAt(base).tree;
    const after = this.commitAt(head).tree;
    return {
      ok: true,
      files: this.changedPaths(before, after).map((path) => ({
        path, status: !before.has(path) ? "added" : !after.has(path) ? "deleted" : "modified",
      })),
    };
  }

  async listFiles(dir: string, ref: string, path: string): Promise<FileList> {
    const sha = await this.resolveRef(dir, ref);
    if (sha === null) return fail(`fatal: Not a valid object name ${ref}`);
    return { ok: true, files: [...this.commitAt(sha).tree.keys()].filter((f) => underPath(f, path)).sort() };
  }

  async isIgnored(dir: string, path: string): Promise<boolean | null> {
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    if (head === null) return null;
    const first = path.split("/")[0] ?? "";
    const patterns = (this.commitAt(head).tree.get(".gitignore") ?? "").split("\n").map((l) => l.trim().replace(/^\//, "").replace(/\/$/, ""));
    return patterns.includes(first);
  }

  // Line counts like `git diff --numstat` for text files: a whole file when added or deleted, else what is left after the common head and tail.
  async changedLines(dir: string, ref: string): Promise<number | null> {
    const changed = await this.changedFiles(dir, ref);
    const co = this.at(dir);
    const head = co === null ? null : this.headSha(co);
    const from = co === null ? null : this.refSha(co, ref);
    if (!changed.ok || head === null || from === null) return null;
    const base = this.mergeBase(from, head);
    const before = base === null ? EMPTY_TREE : this.commitAt(base).tree;
    const after = this.commitAt(head).tree;
    const linesOf = (text: string | undefined): string[] => (text === undefined || text === "" ? [] : text.replace(/\n$/, "").split("\n"));
    let total = 0;
    for (const { path } of changed.files) {
      const a = linesOf(before.get(path));
      const b = linesOf(after.get(path));
      let start = 0;
      while (start < a.length && start < b.length && a[start] === b[start]) start++;
      let end = 0;
      while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
      total += a.length - start - end + (b.length - start - end);
    }
    return total;
  }

  async showFile(dir: string, ref: string, path: string): Promise<FileText> {
    const sha = await this.resolveRef(dir, ref);
    const text = sha === null ? undefined : this.commitAt(sha).tree.get(path);
    return text === undefined ? fail(`fatal: path '${path}' does not exist in '${ref}'`) : { ok: true, text };
  }

  // ---------- scene: state built the way a person would with git ----------

  private freshDir(kind: string): string {
    return `/fake-git/${kind}-${++this.dirs}`;
  }
  private need(dir: string): Checkout {
    const co = this.at(dir);
    if (co === null) throw new Error(`fake git: ${dir} is not a checkout`);
    return co;
  }

  private newRemote(files: Files): string {
    const id = `/fake-git/remote-${++this.dirs}`;
    this.remotes.set(id, new Map([["main", this.makeCommit([], this.withFiles(EMPTY_TREE, files), "initial", undefined).sha]]));
    return id;
  }

  private cloneInto(remote: string, dir: string): Checkout {
    const heads = this.remotes.get(remote);
    const main = heads?.get("main");
    if (heads === undefined || main === undefined) throw new Error(`fake git: no remote ${remote}`);
    const repo: Repo = { remote, heads: new Map([["main", main]]), tracking: new Map(heads) };
    const co: Checkout = { repo, head: { branch: "main" }, untracked: new Map(), isMain: true };
    this.checkouts.set(dir, co);
    return co;
  }

  async createRemote(files: Files): Promise<string> {
    return this.newRemote(files);
  }

  async clone(remote: string): Promise<string> {
    const dir = this.freshDir("clone");
    this.cloneInto(remote, dir);
    return dir;
  }

  async plainDir(): Promise<string> {
    return this.freshDir("plain");
  }

  async newDir(): Promise<string> {
    return this.freshDir("worktree");
  }

  async commit(dir: string, files: Files, message: string, at?: number): Promise<string> {
    const co = this.need(dir);
    const head = this.headSha(co);
    if (head === null) throw new Error("fake git: nothing to commit on");
    const commit = this.makeCommit([head], this.withFiles(this.commitAt(head).tree, files), message, at);
    this.moveHead(co, commit.sha);
    return commit.sha;
  }

  async checkout(dir: string, branch: string, create: boolean): Promise<void> {
    const co = this.need(dir);
    const head = this.headSha(co);
    if (create) {
      if (head === null) throw new Error("fake git: cannot branch from nothing");
      co.repo.heads.set(branch, head);
    } else if (!co.repo.heads.has(branch)) {
      const tracked = co.repo.tracking.get(branch);
      if (tracked === undefined) throw new Error(`fake git: no branch ${branch}`);
      co.repo.heads.set(branch, tracked);
    }
    co.head = { branch };
  }

  async pushBranch(dir: string, branch: string): Promise<void> {
    const co = this.need(dir);
    const sha = co.repo.heads.get(branch);
    const heads = co.repo.remote === null ? undefined : this.remotes.get(co.repo.remote);
    if (sha === undefined || heads === undefined) throw new Error(`fake git: cannot push ${branch}`);
    heads.set(branch, sha);
    co.repo.tracking.set(branch, sha);
  }

  async mergeNoFastForward(dir: string, branch: string): Promise<string> {
    const co = this.need(dir);
    const head = this.headSha(co);
    const other = co.repo.heads.get(branch);
    if (head === null || other === undefined) throw new Error(`fake git: cannot merge ${branch}`);
    const base = this.commitAt(this.mergeBase(head, other) as string).tree;
    const files: Record<string, string | null> = {};
    for (const path of this.changedPaths(base, this.commitAt(other).tree)) files[path] = this.commitAt(other).tree.get(path) ?? null;
    const merge = this.makeCommit([head, other], this.withFiles(this.commitAt(head).tree, files), `merge ${branch}`, undefined);
    this.moveHead(co, merge.sha);
    return merge.sha;
  }

  async writeUntracked(dir: string, path: string, text: string): Promise<void> {
    this.need(dir).untracked.set(path, text);
  }

  async remoteHead(remote: string, branch: string): Promise<string | null> {
    return this.remotes.get(remote)?.get(branch) ?? null;
  }

  // ---------- scenario seam (pipeline scenarios, not the contract) ----------

  // Another change lands on origin/<baseRef> after the merge: the tip moves on and the merge commit stays its ancestor.
  landOnBase(baseRef: string): string {
    const heads = this.scenarioOrigin();
    const tip = this.commitAt(heads.get(baseRef) as string);
    const later = this.makeCommit([tip.sha], this.withFiles(tip.tree, { "later.txt": "landed after the merge" }), "later work", undefined);
    heads.set(baseRef, later.sha);
    return later.sha;
  }

  // The base was rewritten: origin/<baseRef> is now a commit that does not hold the merge commit.
  rewriteBase(baseRef: string): string {
    const heads = this.scenarioOrigin();
    const rewritten = this.makeCommit([], this.withFiles(EMPTY_TREE, { "README.md": "rewritten history" }), "rewritten", undefined);
    heads.set(baseRef, rewritten.sha);
    return rewritten.sha;
  }

  // From the moment the PR is merged, the next `fetches` fetches of origin/<baseRef> still show a base without the merge commit;
  // the one after shows the real tip.
  lagBase(baseRef: string, fetches: number): void {
    this.lagPlan = { baseRef, fetches };
  }
  startLag(): void {
    if (this.lagPlan === null) return;
    const stale = this.makeCommit([], this.withFiles(EMPTY_TREE, { "README.md": "before the merge" }), "before the merge", undefined);
    this.lagging = { baseRef: this.lagPlan.baseRef, fetchesLeft: this.lagPlan.fetches, staleSha: stale.sha };
    this.lagPlan = null;
  }
  private lagPlan: { baseRef: string; fetches: number } | null = null;
  private lagging: { baseRef: string; fetchesLeft: number; staleSha: string } | null = null;

  private scenarioOrigin(): Map<string, string> {
    const heads = this.adoptFrom === null ? undefined : this.remotes.get(this.adoptFrom);
    if (heads === undefined) throw new Error("fake git: not a scenario git");
    return heads;
  }

  // A git whose origin has `main` and `baseRef` plus a merge commit `mergeSha` on it (what GitHub's merge of a PR leaves behind),
  // where any directory the pipeline names is a clone of that origin.
  static forScenario(mergeSha: string, baseRef: string): FakeGit {
    const fake = new FakeGit();
    const remote = fake.newRemote({ "README.md": "app" });
    const heads = fake.remotes.get(remote) as Map<string, string>;
    const main = heads.get("main") as string;
    const merge = fake.makeCommit([main, main], fake.withFiles(fake.commitAt(main).tree, { "merged.txt": "from the PR" }), "merge", undefined, mergeSha);
    heads.set("main", merge.sha);
    heads.set(baseRef, merge.sha);
    fake.adoptFrom = remote;
    return fake;
  }
}
