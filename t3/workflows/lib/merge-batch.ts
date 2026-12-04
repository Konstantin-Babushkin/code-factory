// `cf merge-batch` (L82) on the engine port, so the fake engine can run it: merge the given tasks' PRs in order with `[skip ci]`, cut
// into chunks of `size`, and deploy each chunk once by dispatching the workflows its changed files would have started.
//
//   hold check → plan (PRs, files, workflows; refuses before any merge)
//     → per chunk: per PR [ready → settle (a draft) → checks wait → merge with the marker] → dispatch → wait for the deploy → live test
//
// Any PR that is not green or does not merge stops the batch (the merged ones are reported as NOT deployed); a failed deploy or live
// test sets the repo hold (`cf/hold/<repo>`, as L54) and stops. No PR is reverted: one failure after N merged PRs does not say which.
// The marker, the gates and the checks verdict are the YOLO path's (L54): `ready`, the 2-minute settle of a draft, `waitForChecks`
// 30 minutes, `policy.checksVerdict`; the squash goes through `gh pr merge --subject --body`, which T3.pullRequests.act cannot carry.
// Every I/O sits inside a step or `promise`; policy and the pure plan module come in as arguments (T3 module cache, see pipeline.ts).
import type { Engine, Flow, Sch } from "./ports/engine.ts";
import type { GitHubPort } from "./ports/github.ts";
import type { GitPort } from "./ports/git.ts";
import type * as PlanModule from "./merge-batch-plan.ts";
import type * as PolicyModule from "./policy.ts";

export type BatchTask = { readonly id: string; readonly title: string };
export type BatchConfig = {
  readonly project: string;
  readonly baseRef: string;
  readonly mergeMethod: string;
  readonly runtime?: { readonly enabled?: boolean };
  readonly postMerge?: { readonly command?: string | null; readonly timeoutMinutes?: number };
  readonly mergeBatch?: { readonly size?: number; readonly ignoreWorkflows?: ReadonlyArray<string>; readonly deployTimeoutMinutes?: number };
};
export type BatchPayload = {
  readonly repo: string;
  readonly tasks: ReadonlyArray<BatchTask>;
  readonly size: number;
  readonly config: BatchConfig;
  // `cf merge-batch --dry-run`: the run ends with the plan as its result (or stops with why it is refused) and merges nothing.
  readonly isDryRun?: boolean;
};

export type PlanIo = {
  readonly github: Pick<GitHubPort, "findPrForBranch" | "readChange">;
  readonly git: Pick<GitPort, "fetchBase" | "listFiles" | "showFile">;
  readonly policy: Pick<typeof PolicyModule, "branchFor" | "prFailureText" | "tail">;
  readonly plan: typeof PlanModule;
};
export type Gathered = { readonly plan: PlanModule.Plan; readonly problems: ReadonlyArray<string> };

const EMPTY_PLAN = (size: number, baseRef: string): PlanModule.Plan => ({ size, baseRef, chunks: [] });
const WORKFLOW_FILE = /\.ya?ml$/;

export const readWorkflows = async (
  io: Pick<PlanIo, "git" | "plan">, project: string, baseRef: string,
): Promise<{ readonly ok: true; readonly workflows: ReadonlyArray<PlanModule.WorkflowFile> } | { readonly ok: false; readonly reason: string }> => {
  const ref = `origin/${baseRef}`;
  const listed = await io.git.listFiles(project, ref, io.plan.WORKFLOWS_DIR);
  if (!listed.ok) return { ok: false, reason: `listing ${io.plan.WORKFLOWS_DIR} at ${ref} failed: ${listed.reason}` };
  const workflows: PlanModule.WorkflowFile[] = [];
  for (const path of listed.files.filter((f) => WORKFLOW_FILE.test(f))) {
    const shown = await io.git.showFile(project, ref, path);
    if (!shown.ok) return { ok: false, reason: `reading ${path} at ${ref} failed: ${shown.reason}` };
    workflows.push(io.plan.parseWorkflow(path.slice(path.lastIndexOf("/") + 1), shown.text));
  }
  return { ok: true, workflows };
};

// What the whole batch would do, from what GitHub and the base branch say now. `problems` are the reasons to refuse before a merge.
export const gatherPlan = async (
  io: PlanIo,
  input: { readonly project: string; readonly baseRef: string; readonly tasks: ReadonlyArray<BatchTask>; readonly size: number; readonly config: BatchConfig },
): Promise<Gathered> => {
  const { plan: B, policy: P } = io;
  const empty = (problems: ReadonlyArray<string>): Gathered => ({ plan: EMPTY_PLAN(input.size, input.baseRef), problems });
  const refused = B.configRefusals({ mergeMethod: input.config.mergeMethod, ...(input.config.runtime === undefined ? {} : { runtime: input.config.runtime }) });
  if (refused.length > 0) return empty(refused);
  const ids = input.tasks.map((t) => t.id);
  const repeated = ids.filter((id, i) => ids.indexOf(id) !== i);
  if (repeated.length > 0) return empty([`task listed twice: ${[...new Set(repeated)].join(", ")}`]);

  const fetched = await io.git.fetchBase(input.project, input.baseRef);
  if (!fetched.ok) return empty([`fetch of ${input.baseRef} failed: ${P.tail(fetched.reason, 300)}`]);

  const problems: string[] = [];
  const prs: Array<PlanModule.PlanPr & { readonly files: ReadonlyArray<string> }> = [];
  for (const task of input.tasks) {
    const branch = P.branchFor(task.id, task.title);
    const found = await io.github.findPrForBranch(input.project, branch);
    if (found.kind !== "found") {
      problems.push(`${task.id}: no PR for branch ${branch}${found.kind === "failed" ? ` (${P.tail(found.reason, 200)})` : ""}`);
      continue;
    }
    const read = await io.github.readChange({ project: input.project, url: found.url });
    if (read.kind !== "read") {
      problems.push(`${task.id}: could not read ${found.url}: ${P.prFailureText(read)}`);
      continue;
    }
    const c = read.change;
    if (c.state !== "open") problems.push(`${task.id}: ${found.url} is ${c.state}, not open`);
    else if (c.baseRef !== input.baseRef) problems.push(`${task.id}: ${found.url} targets ${c.baseRef}, not ${input.baseRef}`);
    else if (c.files.length >= B.MAX_PR_FILES) problems.push(`${task.id}: ${found.url} lists ${c.files.length} files, GitHub shows at most ${B.MAX_PR_FILES}: the paths it changes are not all known`);
    else prs.push({ id: task.id, url: found.url, number: c.number, title: c.title, isDraft: c.isDraft, fileCount: c.files.length, files: c.files });
  }
  if (problems.length > 0) return empty(problems);

  const read = await readWorkflows(io, input.project, input.baseRef);
  if (!read.ok) return empty([read.reason]);
  const settings = B.batchSettings(input.config.mergeBatch);
  const plan = B.buildPlan(prs, input.size, input.baseRef, read.workflows, settings.ignoreWorkflows);
  return { plan, problems: B.planProblems(plan) };
};

// ---------- the run ----------

export type MergeStep = { readonly kind: "merged" | "conflict" | "failed"; readonly reason: string; readonly commit: string; readonly files: ReadonlyArray<string> };
export type DeployPlan = { readonly problems: ReadonlyArray<string>; readonly toDispatch: ReadonlyArray<string>; readonly pushGated: ReadonlyArray<string> };
export type Dispatched = { readonly ok: boolean; readonly reason: string; readonly before: ReadonlyArray<number> };
export type LiveResult = { readonly ok: boolean; readonly head: string; readonly tail: string };
export type BatchHold = {
  readonly since: string;
  readonly reason: string;
  readonly pr: string | null;
  readonly revertPr: string | null;
  readonly runId: string | null;
};

export type BatchSchemas = {
  readonly boolean: Sch<boolean>;
  readonly void: Sch<void>;
  readonly strings: Sch<ReadonlyArray<string>>;
  readonly gathered: Sch<Gathered>;
  readonly merge: Sch<MergeStep>;
  readonly deployPlan: Sch<DeployPlan>;
  readonly dispatched: Sch<Dispatched>;
  readonly deployState: Sch<PlanModule.DeployState>;
  readonly live: Sch<LiveResult>;
  readonly hold: Sch<BatchHold>;
};

export type BatchDeps = {
  readonly engine: Engine;
  readonly schemas: BatchSchemas;
  readonly policy: typeof PolicyModule;
  readonly plan: typeof PlanModule;
  readonly github: Pick<GitHubPort, "findPrForBranch" | "readChange" | "readPr" | "explainMergeRefusal" | "mergeWithMessage" | "dispatchWorkflow" | "listWorkflowRuns" | "markReady" | "waitForChecks">;
  readonly git: Pick<GitPort, "fetchBase" | "listFiles" | "showFile">;
  readonly live: (a: { project: string; baseRef: string; runId: string; command: string; timeoutMinutes: number }) => Promise<LiveResult>;
  readonly clock: { readonly now: () => number };
};

const SETTLE = "2 minutes";
const CHECKS_TIMEOUT = "30 minutes";

export const createMergeBatch = (deps: BatchDeps) => {
  const { engine: e, schemas: S, policy: P, plan: B, github } = deps;
  const io = <A>(run: () => Promise<A>) => function* (): Flow<A> {
    return yield* e.promise(run);
  };

  const commitOf = async (ref: { project: string; url: string }): Promise<string> => {
    const read = await github.readPr(ref);
    return read.kind === "read" ? (read.pr.mergeCommit ?? "") : "";
  };

  // One PR: read it, merge it with the marker, give back the verdict and what the merge changed. Safe to run twice: a PR that is
  // merged already (the first run's journal write was lost) is a success with its merge commit.
  const mergeOne = async (ref: { project: string; url: string }, method: "squash" | "merge"): Promise<MergeStep> => {
    const none = { commit: "", files: [] as ReadonlyArray<string> };
    const read = await github.readChange(ref);
    if (read.kind !== "read") return { kind: "failed", reason: `could not read the PR: ${P.prFailureText(read)}`, ...none };
    const change = read.change;
    if (change.state === "merged") return { kind: "merged", reason: "", commit: await commitOf(ref), files: change.files };
    if (change.state !== "open") return { kind: "failed", reason: `the PR is ${change.state}`, ...none };
    const merged = await github.mergeWithMessage(ref, method, B.commitMessage(method, change, ref.url.split("/")[3] ?? ""));
    if (merged.kind === "merged") return { kind: "merged", reason: "", commit: await commitOf(ref), files: change.files };
    const explained = P.mergeVerdictText(await github.explainMergeRefusal(ref, merged.reason));
    if (explained === "merged") return { kind: "merged", reason: "", commit: await commitOf(ref), files: change.files };
    return { kind: explained === "other" ? "failed" : explained, reason: merged.reason, ...none };
  };

  const dispatchPlan = (project: string, baseRef: string, files: ReadonlyArray<string>, ignore: ReadonlyArray<string>) => async (): Promise<DeployPlan> => {
    const read = await readWorkflows(deps, project, baseRef);
    if (!read.ok) return { problems: [read.reason], toDispatch: [], pushGated: [] };
    const d = B.dispatchFor(read.workflows, files, baseRef, ignore);
    return { problems: B.dispatchProblems(d), toDispatch: d.toDispatch, pushGated: d.pushGated };
  };

  const dispatchOne = (project: string, baseRef: string, file: string) => async (): Promise<Dispatched> => {
    const before = await github.listWorkflowRuns(project, file, baseRef);
    if (before.kind !== "read") return { ok: false, reason: `could not list the runs of ${file}: ${P.prFailureText(before)}`, before: [] };
    const sent = await github.dispatchWorkflow(project, file, baseRef);
    return sent.kind === "dispatched" ? { ok: true, reason: "", before: before.runs.map((r) => r.id) } : { ok: false, reason: `dispatch of ${file} failed: ${sent.reason}`, before: [] };
  };

  const pollOne = (project: string, baseRef: string, file: string, before: ReadonlyArray<number>) => async (): Promise<PlanModule.DeployState> => {
    const listed = await github.listWorkflowRuns(project, file, baseRef);
    return listed.kind === "read"
      ? B.deployState(before, listed.runs)
      : { kind: "pending", detail: `could not list the runs of ${file}: ${P.prFailureText(listed)}` };
  };

  function* body(payload: BatchPayload, run: { readonly id: string }): Flow<string> {
    const { repo, tasks, size, config } = payload;
    const { project, baseRef } = config;
    const settings = B.batchSettings(config.mergeBatch);
    const { command, timeoutMinutes } = P.yoloSettings(config).postMerge;
    const holdEntry = e.store.entry(`cf/hold/${repo}`, S.hold);
    yield* e.title(`merge-batch ${repo}: ${tasks.map((t) => t.id).join(" ")}`);
    yield* e.tags(["cf-merge-batch", repo, ...tasks.map((t) => t.id)]);

    const isHeld = yield* e.step("hold-check", S.boolean, function* () {
      return P.isHeld(yield* holdEntry.get);
    });
    if (isHeld) return yield* e.stop(`${repo} is on hold: nothing merged (cf unhold ${repo} first)`);

    const gathered = yield* e.step("plan", S.gathered, io(() => gatherPlan(deps, { project, baseRef, tasks, size, config })));
    const lines = B.planLines(gathered.plan, { repo, postMergeCommand: command });
    if (payload.isDryRun === true) {
      if (gathered.problems.length === 0) return lines.join("\n");
      return yield* e.stop(gathered.plan.chunks.length > 0 ? lines.join("\n") : `refused, nothing would be merged: ${gathered.problems.join("; ")}`);
    }
    if (gathered.problems.length > 0) return yield* e.stop(`refused, nothing merged: ${gathered.problems.join("; ")}`);
    for (const line of lines) yield* e.logInfo(`merge-batch ${run.id}: ${line}`);

    const chunks = gathered.plan.chunks;
    const done: PlanModule.MergedPr[] = [];
    const finished: Array<{ prs: PlanModule.MergedPr[]; deployed: string[]; live: string }> = [];
    // The PRs of chunk `c` from the 0-based index `from` on, and every PR of the later chunks.
    const notMerged = (c: number, from: number): string[] =>
      chunks.flatMap((chunk, ci) => (ci + 1 < c ? [] : chunk.prs.filter((_, pi) => ci + 1 > c || pi >= from))).map((p) => `${p.id} ${p.url}`);

    for (let c = 1; c <= chunks.length; c++) {
      const chunk = chunks[c - 1]!;
      const merged: PlanModule.MergedPr[] = [];
      const changed: Array<ReadonlyArray<string>> = [];
      const state = (from: number, commands: ReadonlyArray<string>): PlanModule.BatchState =>
        ({ repo, done, merged, unmerged: notMerged(c, from), commands });

      // The merged PRs of this chunk stay undeployed: say how to deploy them by hand.
      function* stopMerging(from: number, reason: string): Flow<never> {
        const commands = merged.length === 0 ? [] : yield* e.step(`stop-commands-${c}`, S.strings, io(async () => {
          const planned = await dispatchPlan(project, baseRef, B.unionOf(changed), settings.ignoreWorkflows)();
          return planned.toDispatch.map((f) => B.dispatchCommand(f, baseRef));
        }));
        return yield* e.stop(B.mergeStopReport(state(from, commands), reason));
      }
      function* failVerifying(reason: string): Flow<never> {
        const last = merged[merged.length - 1]!;
        yield* e.step(`hold-${c}`, S.void, function* () {
          yield* holdEntry.set({ since: new Date(deps.clock.now()).toISOString(), reason: B.holdReason(reason, merged), pr: last.url, revertPr: null, runId: run.id });
        });
        return yield* e.stop(B.verifyStopReport(state(chunk.prs.length, []), reason, `cf unhold ${repo}`));
      }

      for (let i = 1; i <= chunk.prs.length; i++) {
        const pr = chunk.prs[i - 1]!;
        const ref = { project, url: pr.url };
        const at = `${c}-${i}`;
        if (pr.isDraft) {
          yield* e.step(`ready-${at}`, S.void, function* () {
            const ready = yield* github.markReady(ref);
            if (ready.kind !== "ready") throw new Error(`mark ready failed: ${P.prFailureText(ready)}`);
          });
          yield* e.sleep(`settle-${at}`, SETTLE); // CI must register its checks: "none" must not mean "not started"
        }
        const verdict = P.checksVerdict(yield* github.waitForChecks(`checks-${at}`, ref, CHECKS_TIMEOUT));
        if (verdict.kind === "merged") return yield* stopMerging(i, `${pr.id} ${pr.url} was merged by someone else while the batch ran, without ${B.SKIP_CI}`);
        if (verdict.kind === "closed") return yield* stopMerging(i - 1, `${pr.id} ${pr.url}: ${verdict.reason}`);
        if (verdict.kind !== "merge") {
          return yield* stopMerging(i - 1, `${pr.id} ${pr.url}: checks ${verdict.kind === "fix" ? "are failing" : `did not finish within ${CHECKS_TIMEOUT}`}`);
        }
        const result = yield* e.step(`merge-${at}`, S.merge, io(() => mergeOne(ref, config.mergeMethod === "merge" ? "merge" : "squash")));
        if (result.kind !== "merged") return yield* stopMerging(i - 1, `${pr.id} ${pr.url} did not merge (${result.kind}): ${P.cut(result.reason, 300)}`);
        merged.push({ id: pr.id, url: pr.url, commit: result.commit });
        changed.push(result.files);
        yield* e.logInfo(`merge-batch ${run.id}: merged ${pr.id} ${pr.url} (${result.commit.slice(0, 9)}) with ${B.SKIP_CI}, chunk ${c}`);
      }

      const planned = yield* e.step(`deploy-plan-${c}`, S.deployPlan, io(dispatchPlan(project, baseRef, B.unionOf(changed), settings.ignoreWorkflows)));
      if (planned.problems.length > 0) return yield* stopMerging(chunk.prs.length, `the chunk cannot be deployed: ${planned.problems.join("; ")}`);
      for (const f of planned.pushGated) yield* e.logInfo(`merge-batch ${run.id}: WARNING ${f} has a job gated on github.event_name == 'push': its dispatch will not run it`);

      const sent: Array<{ file: string; before: ReadonlyArray<number> }> = [];
      for (let j = 1; j <= planned.toDispatch.length; j++) {
        const file = planned.toDispatch[j - 1]!;
        const out = yield* e.step(`dispatch-${c}-${j}`, S.dispatched, io(dispatchOne(project, baseRef, file)));
        if (!out.ok) return yield* failVerifying(out.reason);
        sent.push({ file, before: out.before });
        yield* e.logInfo(`merge-batch ${run.id}: dispatched ${B.dispatchCommand(file, baseRef)}`);
      }

      // The deploy has to finish before the live test: one poll a minute per workflow, for at most deployTimeoutMinutes.
      let pending = sent.map((_, j) => j);
      for (let n = 1; pending.length > 0; n++) {
        if (n > settings.deployTimeoutMinutes) return yield* failVerifying(`${pending.map((j) => sent[j]!.file).join(", ")} did not finish within ${settings.deployTimeoutMinutes} minutes`);
        const still: number[] = [];
        for (const j of pending) {
          const { file, before } = sent[j]!;
          const polled = yield* e.step(`deploy-poll-${c}-${j + 1}-${n}`, S.deployState, io(pollOne(project, baseRef, file, before)));
          if (polled.kind === "failed") return yield* failVerifying(`deploy ${file} failed: ${polled.detail}`);
          if (polled.kind === "pending") still.push(j);
        }
        pending = still;
        if (pending.length > 0) yield* e.sleep(`deploy-wait-${c}-${n}`, "1 minute");
      }

      let live = "none (postMerge.command is not set)";
      if (command !== null) {
        const ran = yield* e.step(`live-${c}`, S.live, io(() => deps.live({ project, baseRef, runId: `${run.id}c${c}`, command, timeoutMinutes })));
        if (!ran.ok) return yield* failVerifying(`live test failed after the deploy of chunk ${c} (${command}): ${P.cut(ran.tail.trim().split("\n").slice(-3).join(" | "), 240)}`);
        live = "passed";
      }
      done.push(...merged);
      finished.push({ prs: merged, deployed: [...planned.toDispatch], live });
    }
    return B.finishReport(repo, finished);
  }

  return { body };
};
