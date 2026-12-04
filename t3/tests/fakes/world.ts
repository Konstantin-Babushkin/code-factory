// A fake of the outside world the pipeline touches besides the engine: a git remote, GitHub (fakes/github.ts), the spend
// transcripts. It keeps what a scenario asserts on: which PRs exist and in what state, what was pushed, merged
// and cleaned up. Answers are scripted per call (the nth rebase, the nth verify, ...) and default to success.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import * as policy from "../../workflows/lib/policy.ts";
import type { ComposeModel, ComposeService } from "../../workflows/lib/policy.ts";
import { createHost } from "../../workflows/lib/ports/host.ts";
import { createRepoOps } from "../../workflows/lib/repo-ops.ts";
import type { DockerState, ServiceLine, UpOutcome } from "./docker.ts";
import { FakeHost } from "./host.ts";
import { FakeRuntime } from "./runtime.ts";
import type { Check, GitOps, Live, Pushed, RedCheck, Rebase, SpendReader, WalkthroughOps } from "../../workflows/lib/pipeline.ts";
import type { FakeClock } from "./engine.ts";
import { FakeGit } from "./git.ts";
import { FakeGitHub, nth, type FakePr, type Scripted } from "./github.ts";
import { FakeShell } from "./shell.ts";

export { MERGE_SHA, type FakePr, type FakePrState } from "./github.ts";
import { MERGE_SHA } from "./github.ts";

// Calls beyond the script (and no repeating last item) go to `otherwise`.
const scripted = <A>(list: Scripted<A>, call: number, otherwise: () => Promise<A>): Promise<A> => {
  const last = list[list.length - 1];
  if (call >= list.length && typeof last !== "function") return otherwise();
  return Promise.resolve(nth(list, call, undefined as A));
};

// The value planted in the product's env file and in its service logs: no step result, brief or PR body may hold it.
export const PLANTED_SECRET = "planted-secret-value-9f3";
export const SCENARIO_INSTANCE = "spike";

export type RuntimeWorld = {
  // CF_INSTANCE of the server; null: not set.
  readonly instance: string | null;
  readonly docker: DockerState;
  readonly up: UpOutcome | (() => UpOutcome);
  // Projects on the daemon that no cf run of this instance made (another instance, nobody).
  readonly foreign: ReadonlyArray<string>;
  readonly stopFails?: boolean;
  readonly serviceLines: ReadonlyArray<ServiceLine>;
  // The model Compose computes for the project: null, the setup does not parse.
  readonly model: (project: string) => ComposeModel | null;
};

export const webModel = (project: string, over: Partial<ComposeService> = {}): ComposeModel => ({
  services: [{
    name: "web", containerName: null, publishedPorts: [], containerPorts: [8080], bindSources: [], networks: ["default"], volumes: [],
    hasHealthcheck: true, ...over,
  }],
  networks: [{ key: "default", name: `${project}_default`, isExternal: false }],
  volumes: [],
});

const defaultRuntimeWorld: RuntimeWorld = {
  instance: SCENARIO_INSTANCE,
  docker: "ready",
  up: "ok",
  foreign: [],
  serviceLines: [{ service: "web", text: `starting with token ${PLANTED_SECRET}` }, { service: "web", text: "listening on 8080" }],
  model: (project) => webModel(project),
};

export class FakeWorld {
  // Rebase, push, revert-by-git and cleanup run the real repo-ops code over this git and the GitHub fake; verify, e2e
  // and the live test (shell commands) stay scripted here until the shell fake runs them.
  readonly fakeGit: FakeGit;
  private readonly ops: ReturnType<typeof createRepoOps>;
  private readonly tempDir = mkdtempSync(join(tmpdir(), "cf-world-"));
  // CF_LIVE_ROOT of the server: the merged base's worktree goes here. null: not set.
  liveRoot: string | null = join(this.tempDir, "live-root");

  // Pull requests, merges, polls, checks standings and the revert: the GitHub fake (fakes/github.ts).
  readonly github: FakeGitHub;
  readonly pushes: { readonly worktree: string; readonly branch: string }[] = [];
  readonly cleaned: { readonly runId: string; readonly branchPrefix: string | null }[] = [];
  readonly liveRuns: { readonly command: string; readonly timeoutMinutes: number }[] = [];
  // The post-merge command of the live check, and where it ran.
  readonly postCommandRuns: { readonly dir: string; readonly command: string; readonly timeoutMinutes: number }[] = [];
  // The merge commits the live check was asked to find on the base.
  // The waits the pipeline asked for between tries, in seconds.
  readonly pauses: number[] = [];
  readonly baseRequests: { readonly mergeCommit: string | null }[] = [];
  readonly redCheckRuns: { readonly worktree: string; readonly testCommand: string | null }[] = [];
  readonly verifyRuns: { readonly worktree: string; readonly command: string }[] = [];
  // The walkthrough step (L82): what the repo says about its gitignore and the PR's size, what each render says (by default it succeeds),
  // and what the pipeline asked for.
  walkthroughFacts: { isIgnored: boolean | null; changedLines: number | null } = { isIgnored: true, changedLines: 500 };
  renders: Scripted<{ ok: true } | { ok: false; reason: string }> = [];
  // The next resets fail with this text (the pages dir cannot be written).
  walkthroughResetFailure: string | null = null;
  readonly walkthroughResets: number[] = [];
  readonly walkthroughRenders: { readonly worktree: string; readonly prNumber: number }[] = [];
  // CF_WALKTHROUGH_PORT of the server; null: not set.
  walkthroughPort: string | null = "7765";
  rebases: Scripted<Rebase> = [];
  verifies: Scripted<Check> = [];
  e2es: Scripted<Check> = [];
  // What each red check finds: by default one new test file that fails on the base.
  redChecks: Scripted<RedCheck> = [];
  lives: Scripted<Live> = [];
  postCommands: Scripted<Live> = [];
  spent: { taskUsd: number; dayUsd: number } = { taskUsd: 0, dayUsd: 0 };
  private calls = { render: 0, rebase: 0, verify: 0, e2e: 0, redCheck: 0, live: 0, postCommand: 0, commit: 0 };

  readonly clock: FakeClock;
  // The product's Compose stack on the daemon: what a scenario asserts on is what this saw (`events`, `projects()`).
  readonly runtime: FakeRuntime;
  // What `git.head` answers; null: the head of the last verify.
  headOverride: string | null = null;
  private lastVerifiedHead = "head0";

  constructor(clock: FakeClock, baseRef = "main", repoUrl = "https://github.com/acme/app", runtime: Partial<RuntimeWorld> = {}) {
    this.clock = clock;
    const world = { ...defaultRuntimeWorld, ...runtime };
    const host = new FakeHost();
    if (world.instance !== null) host.setEnv("CF_INSTANCE", world.instance);
    host.writeFile("/etc/hostname", "cfcontainer0001\n");
    host.writeFile("/run/project.env", `API_TOKEN=${PLANTED_SECRET}\n`);
    this.runtime = new FakeRuntime({ ...world, host, models: (_dir, project) => world.model(project) });
    this.github = new FakeGitHub(clock, repoUrl);
    this.fakeGit = FakeGit.forScenario(MERGE_SHA, baseRef);
    this.github.afterMerge = () => this.fakeGit.startLag();
    this.ops = createRepoOps({ policy, git: this.fakeGit, shell: new FakeShell(), github: this.github, host: createHost({ log: () => {} }), tempDir: this.tempDir, liveRoot: () => this.liveRoot });
  }

  // The run directories repo-ops makes live here, never in the machine's /tmp; runScenario removes them.
  dispose(): void {
    rmSync(this.tempDir, { recursive: true, force: true });
  }

  nextCommit(): string {
    return (++this.calls.commit).toString(16).padStart(40, "0");
  }
  get prs(): FakePr[] {
    return this.github.prs;
  }
  readonly merged = (): FakePr[] => this.github.merged();
  readonly reverts = (): FakePr[] => this.github.reverts();

  readonly git: GitOps = {
    rebase: (worktree, baseRef) => scripted(this.rebases, this.calls.rebase++, () => this.ops.git.rebase(worktree, baseRef)),
    head: async (worktree) => (this.liveRoot !== null && worktree.startsWith(`${this.liveRoot}/`) ? this.ops.git.head(worktree) : this.headOverride ?? this.lastVerifiedHead),
    verify: async (worktree, _baseRef, command) => {
      this.verifyRuns.push({ worktree, command });
      const result = nth(this.verifies, this.calls.verify++, { ok: true, reason: "verify passed", head: "head0", tail: "" });
      this.lastVerifiedHead = result.head;
      return result;
    },
    e2e: async () => nth(this.e2es, this.calls.e2e++, { ok: true, reason: "e2e passed", head: "head0", tail: "" }),
    redCheck: async ({ worktree, testCommand }) => {
      this.redCheckRuns.push({ worktree, testCommand });
      return nth(this.redChecks, this.calls.redCheck++, { files: [{ path: "t3/tests/new.test.ts", isNew: true, outcome: "fails" }] });
    },
    push: async (worktree, branch): Promise<Pushed> => {
      this.pushes.push({ worktree, branch });
      return this.ops.git.push(worktree, branch);
    },
    live: async ({ command, timeoutMinutes }) => {
      this.liveRuns.push({ command, timeoutMinutes });
      return nth(this.lives, this.calls.live++, { ok: true, head: "livehead", tail: "live ok" });
    },
    prepareBase: async (args) => {
      this.baseRequests.push({ mergeCommit: args.mergeCommit });
      return this.ops.git.prepareBase(args);
    },
    commandIn: async ({ dir, command, timeoutMinutes }) => {
      this.postCommandRuns.push({ dir, command, timeoutMinutes });
      return nth(this.postCommands, this.calls.postCommand++, { ok: true, head: "", tail: "post-merge command ok" });
    },
    dropBase: (args) => this.ops.git.dropBase(args),
    revertByGit: (args) => this.ops.git.revertByGit(args),
    cleanup: async (args) => {
      this.cleaned.push({ runId: args.runId, branchPrefix: args.branchPrefix });
      await this.ops.git.cleanup(args);
    },
  };

  readonly walkthrough: WalkthroughOps = {
    skillPath: "/skills/pr-walkthrough/SKILL.md",
    dataPath: (project, prNumber) => `${project}/.pr-walkthroughs/${prNumber}.json`,
    facts: async () => this.walkthroughFacts,
    reset: async ({ prNumber }) => {
      if (this.walkthroughResetFailure !== null) throw new Error(this.walkthroughResetFailure);
      this.walkthroughResets.push(prNumber);
    },
    render: async ({ worktree, prNumber }) => {
      this.walkthroughRenders.push({ worktree, prNumber });
      return nth(this.renders, this.calls.render++, { ok: true });
    },
    pageUrl: (project, prNumber) => policy.walkthroughPageUrl(project, prNumber, this.walkthroughPort),
  };

  readonly spend: SpendReader = {
    read: async () => ({ ...this.spent, timeZone: "Asia/Singapore", unknownModels: [] }),
  };
}
