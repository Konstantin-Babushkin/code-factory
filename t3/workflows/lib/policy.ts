// Pure core policy for cf.ts: the pipeline and YOLO decisions and what several modules share. No T3 globals, no I/O,
// so `node --test` covers it (t3/tests/). The decision groups with their own module: watch.ts (alerts), budget.ts
// (USD spend limits), debt.ts (debt ranking), livecheck.ts (registration and log decisions).
// cf.ts imports this file dynamically with its mtime in the URL, so the T3 module cache is bypassed:
// `make t3.deploy` hot-reloads a change here. It also stamps the deployed cf.ts with a hash of lib/,
// because the loader re-evaluates a workflow file only when its bytes change.

export const tail = (s: string, n = 4000): string => (s.length > n ? `…${s.slice(-n)}` : s);

// The live test's output as the step returns it: at most 4000 characters, the end of the output.
export const LIVE_TAIL_LIMIT = 4000;
export const liveTail = (out: string): string =>
  out.length > LIVE_TAIL_LIMIT ? `…${out.slice(-(LIVE_TAIL_LIMIT - 1))}` : out;

export const slugify = (s: string): string =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

export const branchFor = (id: string, title: string): string => `cf/${id}-${slugify(title)}`;

export type ModelRef = { readonly instanceId: string; readonly model: string };
export const isSameModel = (a: ModelRef, b: ModelRef): boolean =>
  a.instanceId === b.instanceId && a.model === b.model;

export const fill = (tpl: string, vars: Readonly<Record<string, string>>): string =>
  tpl.replace(/\{\{(\w+)\}\}/g, (m: string, k: string) => (k in vars ? vars[k] : m));

export const bullets = (xs: ReadonlyArray<string>): string =>
  xs.length ? xs.map((x) => `- ${x}`).join("\n") : "- (none)";

// ASSUMPTION: a provider usage/rate limit surfaces in a failed agent's reason with one of these.
const LIMIT = /usage limit|rate[ -]?limit|\b429\b|overloaded|quota|too many requests/i;
export const isUsageLimit = (reason: string): boolean => LIMIT.test(reason);

export type GateMode = "human" | "auto" | "none";
// YOLO (L54) turns a human gate into an auto gate: it still asks on questions or high ambiguity.
export const effectiveGateMode = (mode: GateMode, isYolo: boolean): GateMode =>
  isYolo && mode === "human" ? "auto" : mode;

export type PostMerge = { readonly command: string | null; readonly timeoutMinutes: number };
export type YoloSettings = { readonly isYolo: boolean; readonly postMerge: PostMerge };
const DEFAULT_POST_MERGE_MINUTES = 30;
// `yolo` and `postMerge` of a repo config; a missing or mistyped field takes its default, so the
// configs written before cf@3 keep working. Only `yolo: true` turns YOLO on.
export const yoloSettings = (raw: unknown): YoloSettings => {
  const o = asRecord(raw);
  const pm = asRecord(o.postMerge);
  const minutes = pm.timeoutMinutes;
  return {
    isYolo: o.yolo === true,
    postMerge: {
      command: str(pm.command),
      timeoutMinutes: typeof minutes === "number" && Number.isFinite(minutes) && minutes > 0 ? minutes : DEFAULT_POST_MERGE_MINUTES,
    },
  };
};

export type Standing = { readonly state: string; readonly checks: string };
export type ChecksVerdict =
  | { readonly kind: "merge" | "fix" | "ask" | "merged" }
  | { readonly kind: "closed"; readonly reason: string };
// What a YOLO run does once `pullRequests.wait` returned `standing` (null = the wait timed out).
// Merged or closed ends the wait whatever the checks say, so the state is read first.
export const checksVerdict = (standing: Standing | null): ChecksVerdict => {
  if (standing === null) return { kind: "ask" };
  const state = standing.state.toLowerCase();
  if (state === "merged") return { kind: "merged" };
  if (state !== "open") return { kind: "closed", reason: `PR ${state || "state unknown"} on GitHub` };
  if (standing.checks === "passing" || standing.checks === "none") return { kind: "merge" };
  return { kind: standing.checks === "failing" ? "fix" : "ask" };
};

export type MergeOutcome = "merged" | "conflict" | "other";
// What a refused YOLO merge means, from `gh pr view --json mergeable,mergeStateStatus,state` read after
// the refusal. conflict (the PR conflicts with the base, or the base moved): rebase in a fix round.
// GitHub computes mergeability lazily: a read still UNKNOWN after polling counts as a conflict when the
// refusal text says "merge conflicts". other (blocked, unknown, closed, unreadable): a person decides.
export const mergeOutcome = (prJson: string, refusal: string): MergeOutcome => {
  let d: { state?: unknown; mergeable?: unknown; mergeStateStatus?: unknown };
  try {
    d = JSON.parse(prJson) as typeof d;
  } catch {
    return "other";
  }
  if (d === null || typeof d !== "object") return "other";
  if (String(d.state ?? "").toUpperCase() === "MERGED") return "merged";
  if (String(d.state ?? "").toUpperCase() !== "OPEN") return "other";
  const mergeable = String(d.mergeable ?? "").toUpperCase();
  if (mergeable === "CONFLICTING") return "conflict";
  if (mergeable === "UNKNOWN" && /merge conflicts/i.test(refusal)) return "conflict";
  return ["DIRTY", "BEHIND"].includes(String(d.mergeStateStatus ?? "").toUpperCase()) ? "conflict" : "other";
};

// `sh` arguments for a configured command. A login shell sources /etc/profile, which resets PATH and
// drops the server's own entries (where `t3` lives): the server PATH is put back in front of the command.
export const shellArgs = (command: string, serverPath: string | undefined): ReadonlyArray<string> => {
  if (!serverPath) return ["-lc", command];
  const quoted = `'${serverPath.replaceAll("'", `'\\''`)}'`;
  return ["-lc", `PATH=${quoted}:"$PATH"; export PATH; ${command}`];
};

// What a configured command left (ports/shell.ts): one of three results, never an exit code next to raw output.
export type CommandRun =
  | { readonly ok: true; readonly tail: string }
  | { readonly failed: true; readonly exitCode: number; readonly tail: string }
  | { readonly timedOut: true; readonly tail: string };
// A finished process before it is a CommandRun; `exitCode` is null when a signal ended it.
export type RawRun = { readonly exitCode: number | null; readonly isTimedOut: boolean; readonly output: string };

export const settleRun = (raw: RawRun, cut: (output: string) => string): CommandRun => {
  const tail = cut(raw.output);
  if (raw.isTimedOut) return { timedOut: true, tail };
  if (raw.exitCode === 0) return { ok: true, tail };
  return { failed: true, exitCode: raw.exitCode ?? 1, tail };
};

// The `Check` fields of a step that ran a configured command: `<label> passed`, `<label> exit <code>`, `<label> timed out`.
export const describeRun = (label: string, run: CommandRun): { readonly ok: boolean; readonly reason: string; readonly tail: string } => {
  if ("ok" in run) return { ok: true, reason: `${label} passed`, tail: run.tail };
  if ("failed" in run) return { ok: false, reason: `${label} exit ${run.exitCode}`, tail: run.tail };
  return { ok: false, reason: `${label} timed out`, tail: run.tail };
};

export type Hold = {
  readonly since: string;
  readonly reason: string;
  readonly pr: string | null;
  readonly revertPr: string | null;
  readonly runId: string | null;
};
export const isHeld = (hold: Hold | null): boolean => hold !== null;

// What cf/alerts/hold/<repo> records: "on:<since>" while that hold is set, else "off".
export const holdRecord = (hold: Hold | null): string => (hold === null ? "off" : `on:${hold.since}`);
export const holdTransition = (prevRecorded: string | null, hold: Hold | null): "on" | "off" | "none" => {
  if (hold !== null) return prevRecorded === holdRecord(hold) ? "none" : "on";
  return prevRecorded?.startsWith("on:") ? "off" : "none";
};

// The fresh worktree of origin/<base> that the post-merge command runs in: one per run.
export const liveDirName = (runId: string): string => `cf-live-${runId.replace(/[^A-Za-z0-9]/g, "").slice(-24)}`;

type PrListItem = { readonly url: string; readonly title: string; readonly body: string };
// The open revert PR of PR `number` (GitHub titles it `Revert "<title>"` and says `Reverts <repo>#<n>`).
export const pickRevertPr = (listJson: string, number: string, prTitle: string): string | null => {
  if (!/^\d+$/.test(number)) return null;
  let list: unknown;
  try {
    list = JSON.parse(listJson);
  } catch {
    return null;
  }
  const items = (Array.isArray(list) ? list : []).map(asRecord)
    .map((x): PrListItem => ({ url: str(x.url) ?? "", title: str(x.title) ?? "", body: str(x.body) ?? "" }));
  const byBody = new RegExp(`\\bReverts\\s+\\S*#${number}\\b`);
  const hit = items.find((x) => x.url !== "" && byBody.test(x.body))
    ?? items.find((x) => x.url !== "" && x.title.startsWith("Revert") && x.title.includes(prTitle));
  return hit?.url ?? null;
};

// `git revert` arguments for a merge commit with `parents` parents: a merge commit needs `-m 1`.
export const revertArgs = (sha: string, parents: number): ReadonlyArray<string> =>
  parents > 1 ? ["revert", "--no-edit", "-m", "1", sha] : ["revert", "--no-edit", sha];


// "pass" goes on without a person; "ask" puts the stage's output to one.
export const gateDecision = (
  mode: GateMode, ambiguity: number, questions: ReadonlyArray<string>, maxAmbiguity: number,
): "pass" | "ask" => {
  if (mode === "none") return "pass";
  if (mode === "human") return "ask";
  return ambiguity <= maxAmbiguity && questions.length === 0 ? "pass" : "ask";
};

// Slots: ids of runs holding one. Ended runs (not in `live`) drop out; `runId` joins if room.
export const nextRunning = (
  current: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string, maxRunning: number,
): ReadonlyArray<string> => {
  const kept = current.filter((x) => live.has(x) || x === runId);
  return kept.includes(runId) || kept.length >= maxRunning ? kept : [...kept, runId];
};

export const isReviewCapReached = (
  reviewing: ReadonlyArray<string>, live: ReadonlySet<string>, runId: string, cap: number,
): boolean => reviewing.filter((x) => live.has(x) && x !== runId).length >= cap;

export const withoutId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  xs.filter((x) => x !== id);

export const withId = (xs: ReadonlyArray<string>, id: string): ReadonlyArray<string> =>
  [...withoutId(xs, id), id];

// Allocated task ids start at T-0102 (T-0101 was the first cf@1 task).
export const FIRST_ID_COUNTER = 102;
export const taskId = (n: number): string => `T-${String(n).padStart(4, "0")}`;

export type PrReview = {
  readonly state: string;
  readonly submittedAt: string;
  readonly body: string;
  readonly author?: { readonly login?: string };
};
// The newest "changes requested" review submitted after `since` (ISO time), as fix feedback.
export const changesRequestedSince = (reviews: ReadonlyArray<PrReview>, since: string): string | null => {
  const hit = reviews.filter((r) => r.state === "CHANGES_REQUESTED" && r.submittedAt > since).pop();
  return hit ? `${hit.author?.login ?? "reviewer"}: ${hit.body || "(no summary; see inline comments)"}` : null;
};

// ---------- shared by the cf body and cf-watch (the alert decisions are in watch.ts) ----------

// A run that has not ended; liveCfRuns and cf-watch's question-state prune use the same set.
export const isLiveStatus = (status: unknown): boolean => ["running", "waiting", "paused"].includes(String(status));

export const cut = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export const isSha = (s: string): boolean => /^[0-9a-f]{40}$/.test(s);

const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

export type Pause = { readonly until: string; readonly reason: string } | null;

// Whole minutes left of the pause, rounded up; 0 with no entry or an expired one.
export const pauseRemainingMinutes = (pause: Pause, now: number): number =>
  pause === null ? 0 : Math.max(0, Math.ceil((Date.parse(pause.until) - now) / 60000));

// cf@4 waits on the cf-pause channel at most this long before it re-reads the pause, so a pause that
// was extended or shortened is noticed even when no signal comes (L57).
export const PAUSE_RECHECK_MINUTES = 10;
export const pauseWaitMinutes = (remaining: number): number => Math.min(remaining, PAUSE_RECHECK_MINUTES);
