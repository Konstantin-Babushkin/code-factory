// The pure decisions of `cf merge-batch` (L82): how a list of PRs is cut into deploy chunks, the squash message that keeps CI
// from running on a merge, which workflows of the repo a chunk must dispatch afterwards (GitHub matches a workflow's `paths:`
// against the one push that triggers it, so a `[skip ci]` merge is never deployed by a later push), how a deploy run is judged,
// and the texts a stop or a finish reports. No I/O: lib/merge-batch.ts feeds it what GitHub and git answered.
// Matching errs toward dispatching: an extra dispatch costs a deploy, a missed one leaves merged code undeployed.

import type { WorkflowRunInfo } from "./ports/github.ts";

export const SKIP_CI = "[skip ci]";
export const DEFAULT_BATCH_SIZE = 10;
export const DEFAULT_DEPLOY_TIMEOUT_MINUTES = 60;
export const WORKFLOWS_DIR = ".github/workflows";
// GitHub's REST list of a PR's files stops at 3000: a PR that long may have more, so its union would not be known.
export const MAX_PR_FILES = 3000;
const BODY_LIMIT = 20000;

const truncated = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

// ---------- settings ----------

export type BatchSettings = {
  readonly ignoreWorkflows: ReadonlyArray<string>;
  readonly deployTimeoutMinutes: number;
};
// The `mergeBatch` block of a repo config; the size is the CLI's (`--size`, else this block, else 10) and travels in the payload.
export const batchSettings = (raw: { readonly ignoreWorkflows?: ReadonlyArray<string>; readonly deployTimeoutMinutes?: number } | undefined): BatchSettings => ({
  ignoreWorkflows: raw?.ignoreWorkflows ?? [],
  deployTimeoutMinutes: raw?.deployTimeoutMinutes !== undefined && raw.deployTimeoutMinutes > 0 ? raw.deployTimeoutMinutes : DEFAULT_DEPLOY_TIMEOUT_MINUTES,
});

// What cannot be batched at all, before a PR is read. The marker lives in the squash message, and the post-merge agent check of
// a runtime repo (L61) runs per merged PR in each task's own run, i.e. after every skipped merge.
// A rebase merge writes no commit of its own, so it has no message for the marker.
export const MARKABLE_METHODS: ReadonlyArray<string> = ["squash", "merge"];
export const configRefusals = (cfg: { readonly mergeMethod: string; readonly runtime?: { readonly enabled?: boolean } }): ReadonlyArray<string> => [
  ...(MARKABLE_METHODS.includes(cfg.mergeMethod) ? [] : [`mergeMethod is ${cfg.mergeMethod}: only a squash or a merge commit has a message that can carry ${SKIP_CI}`]),
  ...(cfg.runtime?.enabled === true
    ? ["runtime.enabled is on: each task's run would run its own post-merge live check after every merged PR, not once after the deploy (L61, L82)"]
    : []),
];

// ---------- chunks and the squash message ----------

export const chunksOf = <T>(items: ReadonlyArray<T>, size: number): ReadonlyArray<ReadonlyArray<T>> => {
  const chunks: T[][] = [];
  for (let i = 0; i < items.length; i += size) chunks.push(items.slice(i, i + size));
  return chunks;
};

// GitHub's own squash subject, `<title> (#<number>)`; the body is the PR description and the marker on a line of its own.
export const squashMessage = (pr: { readonly title: string; readonly number: number; readonly body: string }): { readonly subject: string; readonly body: string } => {
  const description = truncated(pr.body.trim(), BODY_LIMIT);
  return { subject: `${pr.title} (#${pr.number})`, body: description === "" ? SKIP_CI : `${description}\n\n${SKIP_CI}` };
};

// A merge commit's own message, as GitHub writes it (`Merge pull request #<n> from <owner>/<branch>`, the PR title as the body), plus the marker.
export const mergeCommitMessage = (pr: { readonly title: string; readonly number: number; readonly headRef: string }, owner: string): { readonly subject: string; readonly body: string } =>
  ({ subject: `Merge pull request #${pr.number} from ${owner}/${pr.headRef}`, body: `${truncated(pr.title.trim(), BODY_LIMIT)}\n\n${SKIP_CI}` });

// The message of the merge a batch makes with `method`, the marker on the last line.
export const commitMessage = (
  method: "squash" | "merge", pr: { readonly title: string; readonly number: number; readonly body: string; readonly headRef: string }, owner: string,
): { readonly subject: string; readonly body: string } => (method === "squash" ? squashMessage(pr) : mergeCommitMessage(pr, owner));

// ---------- workflow files ----------

export type PushTrigger = {
  readonly branches: ReadonlyArray<string> | null;
  readonly branchesIgnore: ReadonlyArray<string> | null;
  readonly paths: ReadonlyArray<string> | null;
  readonly pathsIgnore: ReadonlyArray<string> | null;
  // `tags:` and no `branches:`: GitHub starts the workflow only for a tag push.
  readonly isTagOnly: boolean;
};
export type WorkflowFile =
  | {
    readonly kind: "read";
    readonly file: string;
    readonly push: PushTrigger | null;
    readonly isDispatchable: boolean;
    // Some job is gated on `github.event_name == 'push'`: a dispatch starts the run but that job is skipped.
    readonly isPushGated: boolean;
  }
  | { readonly kind: "unreadable"; readonly file: string; readonly reason: string };

type Node = null | string | ReadonlyArray<Node> | { readonly [key: string]: Node };
type Line = { readonly indent: number; readonly text: string };
class Unreadable extends Error {}

const stripComment = (line: string): string => {
  let quote = "";
  for (let i = 0; i < line.length; i++) {
    const c = line[i]!;
    if (quote !== "") {
      if (c === quote) quote = "";
    } else if (c === "'" || c === '"') quote = c;
    else if (c === "#" && (i === 0 || /\s/.test(line[i - 1]!))) return line.slice(0, i);
  }
  return line;
};

const unquote = (s: string): string => {
  const t = s.trim();
  const isQuoted = t.length >= 2 && (t[0] === '"' || t[0] === "'") && t[t.length - 1] === t[0];
  return isQuoted ? t.slice(1, -1) : t;
};

const splitFlow = (inner: string): ReadonlyArray<string> => {
  const parts: string[] = [];
  let quote = "";
  let current = "";
  for (const c of inner) {
    if (quote !== "") {
      if (c === quote) quote = "";
      current += c;
    } else if (c === "'" || c === '"') {
      quote = c;
      current += c;
    } else if (c === ",") {
      parts.push(current);
      current = "";
    } else current += c;
  }
  parts.push(current);
  return parts.map(unquote).filter((p) => p !== "");
};

const scalar = (raw: string): Node => {
  const v = raw.trim();
  if (v.startsWith("[")) {
    if (!v.endsWith("]")) throw new Unreadable(`a list that does not end on its line: ${truncated(v, 40)}`);
    return splitFlow(v.slice(1, -1));
  }
  if (/^[{|>&*!]/.test(v)) throw new Unreadable(`${truncated(v, 40)} is not a plain value`);
  return unquote(v);
};

const KEY = /^("[^"]*"|'[^']*'|[^\s:'"-][^:]*?)\s*:(?:\s+(.*))?$/;
const isItem = (text: string): boolean => text === "-" || text.startsWith("- ");

// A block of keys and lists, as deep as a workflow's `on:` goes.
const parseBlock = (lines: ReadonlyArray<Line>, from: number): { node: Node; next: number } => {
  const indent = lines[from]!.indent;
  if (isItem(lines[from]!.text)) {
    const items: Node[] = [];
    let i = from;
    while (i < lines.length && lines[i]!.indent === indent && isItem(lines[i]!.text)) {
      const item = lines[i]!.text.slice(1).trim();
      if (item === "" || KEY.test(item)) throw new Unreadable(`a list item that is not a plain value: ${truncated(item, 40)}`);
      items.push(scalar(item));
      i++;
    }
    return { node: items, next: i };
  }
  const map: { [key: string]: Node } = {};
  let i = from;
  while (i < lines.length && lines[i]!.indent === indent && !isItem(lines[i]!.text)) {
    const m = KEY.exec(lines[i]!.text);
    if (m === null) throw new Unreadable(`not a key: ${truncated(lines[i]!.text, 40)}`);
    const key = unquote(m[1]!);
    const rest = (m[2] ?? "").trim();
    i++;
    if (rest !== "") {
      map[key] = scalar(rest);
      continue;
    }
    const child = lines[i];
    const hasChild = child !== undefined && (child.indent > indent || (child.indent === indent && isItem(child.text)));
    if (!hasChild) {
      map[key] = null;
      continue;
    }
    const parsed = parseBlock(lines, i);
    map[key] = parsed.node;
    i = parsed.next;
  }
  if (i < lines.length && lines[i]!.indent > indent) throw new Unreadable(`unexpected indent at: ${truncated(lines[i]!.text, 40)}`);
  return { node: map, next: i };
};

const logicalLines = (raw: ReadonlyArray<string>): ReadonlyArray<Line> =>
  raw.map((l) => ({ l: stripComment(l).trimEnd() })).filter(({ l }) => l.trim() !== "").map(({ l }) => {
    if (/^\s*\t/.test(l)) throw new Unreadable("a tab in the indentation");
    return { indent: l.length - l.trimStart().length, text: l.trim() };
  });

const ON_KEY = /^(?:on|"on"|'on'|true)\s*:(?:\s+(.*))?$/;

// The `on:` node of a workflow file: from its top-level line to the next top-level key.
const onNode = (text: string): Node | undefined => {
  const all = text.split("\n").map((l) => l.replace(/\r$/, ""));
  const at = all.findIndex((l) => ON_KEY.test(stripComment(l).trimEnd()));
  if (at === -1) return undefined;
  const header = ON_KEY.exec(stripComment(all[at]!).trimEnd())!;
  const inline = (header[1] ?? "").trim();
  if (inline !== "") return scalar(inline);
  const block: string[] = [];
  for (const l of all.slice(at + 1)) {
    const content = stripComment(l).trim();
    if (content !== "" && !/^\s/.test(l) && !isItem(content)) break;
    block.push(l);
  }
  const lines = logicalLines(block);
  if (lines.length === 0) return null;
  const parsed = parseBlock(lines, 0);
  if (parsed.next < lines.length) throw new Unreadable(`unexpected indent at: ${truncated(lines[parsed.next]!.text, 40)}`);
  return parsed.node;
};

const asList = (n: Node | undefined, what: string): ReadonlyArray<string> | null => {
  if (n === undefined || n === null) return null;
  if (typeof n === "string") return [n];
  if (Array.isArray(n) && n.every((x): x is string => typeof x === "string")) return n;
  throw new Unreadable(`${what} is not a list of patterns`);
};

const PUSH_KEYS = new Set(["branches", "branches-ignore", "tags", "tags-ignore", "paths", "paths-ignore"]);

const pushTrigger = (n: Node | undefined): PushTrigger => {
  if (n === null || n === undefined || typeof n === "string" || Array.isArray(n)) {
    if (typeof n === "string" || Array.isArray(n)) throw new Unreadable("push has a value that is not a block of filters");
    return { branches: null, branchesIgnore: null, paths: null, pathsIgnore: null, isTagOnly: false };
  }
  const map = n as { readonly [key: string]: Node };
  for (const key of Object.keys(map)) if (!PUSH_KEYS.has(key)) throw new Unreadable(`push.${key} is not a filter this reads`);
  const branches = asList(map.branches, "push.branches");
  const branchesIgnore = asList(map["branches-ignore"], "push.branches-ignore");
  const tagged = map.tags !== undefined || map["tags-ignore"] !== undefined;
  return {
    branches, branchesIgnore, paths: asList(map.paths, "push.paths"), pathsIgnore: asList(map["paths-ignore"], "push.paths-ignore"),
    isTagOnly: tagged && branches === null && branchesIgnore === null,
  };
};

const PUSH_GATE = /github\.event_name\s*==\s*['"]push['"]/;

export const parseWorkflow = (file: string, text: string): WorkflowFile => {
  try {
    const on = onNode(text);
    if (on === undefined) return { kind: "unreadable", file, reason: "no top-level `on:`" };
    const events: ReadonlyArray<string> = on === null ? [] : typeof on === "string" ? [on] : Array.isArray(on) ? on.map(String) : Object.keys(on);
    const map = on !== null && typeof on === "object" && !Array.isArray(on) ? (on as { readonly [key: string]: Node }) : {};
    const push = events.includes("push") ? pushTrigger(map.push) : null;
    for (const pattern of [...(push?.branches ?? []), ...(push?.branchesIgnore ?? []), ...(push?.paths ?? []), ...(push?.pathsIgnore ?? [])]) globRegex(pattern.replace(/^!/, ""));
    return { kind: "read", file, push, isDispatchable: events.includes("workflow_dispatch"), isPushGated: PUSH_GATE.test(text) };
  } catch (error) {
    if (error instanceof Unreadable || error instanceof SyntaxError) return { kind: "unreadable", file, reason: error.message };
    throw error;
  }
};

// ---------- filter patterns ----------

// GitHub's filter patterns: `*` stops at `/`, `**` does not, `?` and `+` repeat the character before them, `[...]` is a class.
export const globRegex = (pattern: string): RegExp => {
  let out = "";
  for (let i = 0; i < pattern.length; i++) {
    const c = pattern[i]!;
    if (c === "*") {
      if (pattern[i + 1] !== "*") out += "[^/]*";
      else if (pattern[i + 2] === "/") {
        out += "(?:.*/)?";
        i += 2;
      } else {
        out += ".*";
        i += 1;
      }
    } else if (c === "?" || c === "+") out += c;
    else if (c === "[" && pattern.indexOf("]", i + 1) !== -1) {
      const end = pattern.indexOf("]", i + 1);
      out += pattern.slice(i, end + 1);
      i = end;
    } else out += c.replace(/[.\\^$()[\]{}|]/g, "\\$&");
  }
  return new RegExp(`^${out}$`);
};

// Patterns are read in order; a `!` pattern takes a match back.
export const matchesFilter = (patterns: ReadonlyArray<string>, text: string): boolean => {
  let isMatched = false;
  for (const pattern of patterns) {
    const isNegated = pattern.startsWith("!");
    if (globRegex(isNegated ? pattern.slice(1) : pattern).test(text)) isMatched = !isNegated;
  }
  return isMatched;
};

// Whether a push of `files` to `baseRef` starts the workflow.
export const pushStarts = (push: PushTrigger, baseRef: string, files: ReadonlyArray<string>): boolean => {
  if (push.isTagOnly) return false;
  if (push.branches !== null && !matchesFilter(push.branches, baseRef)) return false;
  if (push.branchesIgnore !== null && matchesFilter(push.branchesIgnore, baseRef)) return false;
  if (push.paths !== null) return files.some((f) => matchesFilter(push.paths!, f));
  if (push.pathsIgnore !== null) return files.some((f) => !matchesFilter(push.pathsIgnore!, f));
  return true;
};

// ---------- what a chunk dispatches ----------

export type Dispatch = {
  // Workflow files to run with `gh workflow run <file> --ref <base>`, in the order of the repo's files.
  readonly toDispatch: ReadonlyArray<string>;
  // Start on this chunk's push but have no `workflow_dispatch`, and the repo config does not list them in `mergeBatch.ignoreWorkflows`.
  readonly cannotDispatch: ReadonlyArray<string>;
  readonly unreadable: ReadonlyArray<string>;
  // In `toDispatch`, but a job is gated on `github.event_name == 'push'`: the dispatch will not run it.
  readonly pushGated: ReadonlyArray<string>;
};

export const dispatchFor = (
  workflows: ReadonlyArray<WorkflowFile>, files: ReadonlyArray<string>, baseRef: string, ignoreWorkflows: ReadonlyArray<string>,
): Dispatch => {
  const toDispatch: string[] = [];
  const cannotDispatch: string[] = [];
  const unreadable: string[] = [];
  const pushGated: string[] = [];
  for (const w of workflows) {
    if (w.kind === "unreadable") {
      unreadable.push(`${w.file} (${w.reason})`);
      continue;
    }
    if (w.push === null || !pushStarts(w.push, baseRef, files) || ignoreWorkflows.includes(w.file)) continue;
    if (!w.isDispatchable) cannotDispatch.push(w.file);
    else {
      toDispatch.push(w.file);
      if (w.isPushGated) pushGated.push(w.file);
    }
  }
  return { toDispatch, cannotDispatch, unreadable, pushGated };
};

export const dispatchProblems = (d: Dispatch): ReadonlyArray<string> => [
  ...d.cannotDispatch.map((f) => `${f} starts on this chunk's push but has no workflow_dispatch trigger: with ${SKIP_CI} on every merge it would never run (add the trigger, or list it in mergeBatch.ignoreWorkflows if it needs no run)`),
  ...d.unreadable.map((f) => `cannot read the triggers of ${f}`),
];

// ---------- the plan ----------

export type PlanPr = {
  readonly id: string;
  readonly url: string;
  readonly number: number;
  readonly title: string;
  readonly isDraft: boolean;
  readonly fileCount: number;
};
export type PlanChunk = {
  readonly prs: ReadonlyArray<PlanPr>;
  readonly files: ReadonlyArray<string>;
  readonly dispatch: Dispatch;
};
export type Plan = { readonly size: number; readonly baseRef: string; readonly chunks: ReadonlyArray<PlanChunk> };

export const unionOf = (lists: ReadonlyArray<ReadonlyArray<string>>): ReadonlyArray<string> => [...new Set(lists.flat())].sort();

export const buildPlan = (
  prs: ReadonlyArray<PlanPr & { readonly files: ReadonlyArray<string> }>, size: number, baseRef: string,
  workflows: ReadonlyArray<WorkflowFile>, ignoreWorkflows: ReadonlyArray<string>,
): Plan => ({
  size,
  baseRef,
  chunks: chunksOf(prs, size).map((chunk) => {
    const files = unionOf(chunk.map((p) => p.files));
    return {
      prs: chunk.map(({ files: _files, ...rest }) => rest),
      files,
      dispatch: dispatchFor(workflows, files, baseRef, ignoreWorkflows),
    };
  }),
});

export const planProblems = (plan: Plan): ReadonlyArray<string> =>
  plan.chunks.flatMap((c, i) => dispatchProblems(c.dispatch).map((p) => `chunk ${i + 1}: ${p}`));

export const dispatchCommand = (file: string, baseRef: string): string => `gh workflow run ${file} --ref ${baseRef}`;

// The dry run and the first line of a started run.
export const planLines = (
  plan: Plan, input: { readonly repo: string; readonly postMergeCommand: string | null },
): ReadonlyArray<string> => {
  const total = plan.chunks.reduce((n, c) => n + c.prs.length, 0);
  const lines = [`merge-batch ${input.repo}: ${total} PR${total === 1 ? "" : "s"}, size ${plan.size} -> ${plan.chunks.length} chunk${plan.chunks.length === 1 ? "" : "s"}, merged in the order given`];
  plan.chunks.forEach((c, i) => {
    lines.push("", `chunk ${i + 1}/${plan.chunks.length}: ${c.prs.length} PR${c.prs.length === 1 ? "" : "s"}, all merged with ${SKIP_CI} (one deploy unit)`);
    c.prs.forEach((p, j) => lines.push(`  ${j + 1}. ${p.id}  #${p.number}  ${p.title}  (${p.fileCount} file${p.fileCount === 1 ? "" : "s"}${p.isDraft ? ", draft: marked ready first" : ""})  ${SKIP_CI}`));
    lines.push(c.dispatch.toDispatch.length === 0
      ? "  deploy: no workflow's paths match this chunk's files, nothing is dispatched"
      : `  deploy after the last merge: ${c.dispatch.toDispatch.map((f) => dispatchCommand(f, plan.baseRef)).join("; ")}`);
    for (const f of c.dispatch.pushGated) lines.push(`  WARNING ${f} has a job gated on github.event_name == 'push': a dispatch will not run it`);
    for (const p of dispatchProblems(c.dispatch)) lines.push(`  REFUSED ${p}`);
    lines.push(input.postMergeCommand === null
      ? "  live test: none (postMerge.command is not set)"
      : `  live test after the deploy has finished: ${input.postMergeCommand}`);
  });
  lines.push("", "A PR that fails to merge stops the batch: the PRs merged before it stay merged and are NOT deployed.");
  return lines;
};

// ---------- a deploy run ----------

export type DeployState =
  | { readonly kind: "pending"; readonly detail: string }
  | { readonly kind: "success"; readonly detail: string }
  | { readonly kind: "failed"; readonly detail: string };

// The runs of a workflow that did not exist before the dispatch. A run someone else started in the same minute is judged too.
export const deployState = (before: ReadonlyArray<number>, runs: ReadonlyArray<WorkflowRunInfo>): DeployState => {
  const fresh = runs.filter((r) => !before.includes(r.id));
  if (fresh.length === 0) return { kind: "pending", detail: "no run of the dispatch is listed yet" };
  const failed = fresh.find((r) => r.status === "completed" && r.conclusion !== "success");
  if (failed !== undefined) return { kind: "failed", detail: `run ${failed.url || failed.id} ended ${failed.conclusion || "without a conclusion"}` };
  const running = fresh.find((r) => r.status !== "completed");
  if (running !== undefined) return { kind: "pending", detail: `run ${running.url || running.id} is ${running.status}` };
  return { kind: "success", detail: `run ${fresh[0]!.url || fresh[0]!.id} succeeded` };
};

// ---------- reports ----------

export type MergedPr = { readonly id: string; readonly url: string; readonly commit: string };
export type BatchState = {
  readonly repo: string;
  // Chunks merged, deployed and live-tested before the one that stopped.
  readonly done: ReadonlyArray<MergedPr>;
  // Merged in the chunk that stopped.
  readonly merged: ReadonlyArray<MergedPr>;
  // Not merged: the PR that failed first, then those after it.
  readonly unmerged: ReadonlyArray<string>;
  readonly commands: ReadonlyArray<string>;
};
const prList = (prs: ReadonlyArray<MergedPr>): string => (prs.length === 0 ? "none" : prs.map((p) => `${p.id} ${p.url} (${p.commit.slice(0, 9) || "no commit"})`).join(", "));

// A PR could not be merged, or the chunk's merges could not be dispatched: nothing deploys, nothing continues.
export const mergeStopReport = (s: BatchState, reason: string): string => [
  `merge-batch ${s.repo} stopped: ${reason}`,
  `merged and deployed in earlier chunks: ${prList(s.done)}`,
  `merged in this chunk and NOT deployed (${SKIP_CI}, no workflow dispatched, no live test run): ${prList(s.merged)}`,
  `not merged: ${s.unmerged.length === 0 ? "none" : s.unmerged.join(", ")}`,
  ...(s.merged.length === 0 || s.commands.length === 0
    ? []
    : [`to deploy what is merged, by hand: ${s.commands.join("; ")}`]),
  "The batch does not continue by itself: fix the cause, then run cf merge-batch again for the PRs listed as not merged.",
].join("\n");

// The deploy or the live test of a chunk failed: the chunk is merged; which PR broke it is not known.
export const verifyStopReport = (s: BatchState, reason: string, holdCommand: string): string => [
  `merge-batch ${s.repo} stopped after merging a chunk: ${reason}`,
  `merged and deployed in earlier chunks: ${prList(s.done)}`,
  `merged in this chunk (all ${SKIP_CI}; no PR was reverted: the failure does not say which of them broke it): ${prList(s.merged)}`,
  `not merged: ${s.unmerged.length === 0 ? "none" : s.unmerged.join(", ")}`,
  `${s.repo} is on hold: new tasks wait until \`${holdCommand}\`. Find the culprit and revert it (or all of the chunk) by hand.`,
].join("\n");

export const holdReason = (reason: string, merged: ReadonlyArray<MergedPr>): string =>
  truncated(`merge-batch: ${reason}; merged in the chunk: ${prList(merged)}`, 1500);

export const finishReport = (repo: string, chunks: ReadonlyArray<{ readonly prs: ReadonlyArray<MergedPr>; readonly deployed: ReadonlyArray<string>; readonly live: string }>): string =>
  [`merge-batch ${repo}: ${chunks.reduce((n, c) => n + c.prs.length, 0)} PRs merged in ${chunks.length} chunk${chunks.length === 1 ? "" : "s"}`,
    ...chunks.map((c, i) => `chunk ${i + 1}: ${prList(c.prs)}; deployed: ${c.deployed.length === 0 ? "nothing to dispatch" : c.deployed.join(", ")}; live test: ${c.live}`)].join("\n");
