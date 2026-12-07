# Decision log

Locked MVP decisions. Cite by id (L01, L02, ...). Entries are edited in place to
stay true; git history is the audit trail. Agents change an entry only on
operator instruction. The log describes the target MVP architecture: code lags
until the lifecycle rewrite (L18, L20). Target architecture that is not in the MVP
lives in `ideal_decisions.md` (I01, I02, ...) and is promoted here when its
trigger fires.

## L01 — Stack

Python 3.14 + uv, mypy strict, ruff, pytest, import-linter. Reason: typed
boundaries (Pydantic-style schemas for task files and agent outputs), easy
subprocess/git orchestration, matches the operator's house values.

## L02 — Standalone, dev-only tool

code-factory is its own repo, used only by developers, like a library/tool for
building software. It drives work in *target* repos; it is never deployed as a
service. Reason: operator decision (2026-11-06).

## L03 — File-based task store, one writer (superseded, see decision_log_v1.md)

## L04 — Alignment is a gate on any stage, human approval by default

Any stage may declare `gate: human|auto|none` (L18). By default the human
approves the artifacts of `discuss` and `plan` before work moves on, so
alignment happens more than once. `auto` passes when the artifact's declared
`gate_field` (e.g. `ambiguity`) is within `auto_gate_max_ambiguity`. Reason:
operator decision (2026-11-06); practitioner reports name review bandwidth as the
bottleneck, so human effort moves to the spec and plan.

## L05 — WIP cap on work awaiting human review

New implementation work pauses while the number of tasks waiting at the final
human review gate (the `publish_pr` stage) is at the cap. Cap is configurable in
the 5-10 range. Reason: operator decision (2026-11-06); limits stale branches and
review rot.

## L06 — Dogfood: first target repo is code-factory itself

v0 is built by hand (gsd); once the loop works, code-factory processes its own
backlog. The runner executes from a pinned install, not from the working tree it
is modifying. Reason: operator decision (2026-11-06).

## L07 — Deterministic tick, code-first watchdog (superseded, see decision_log_v1.md)

## L08 — One task = one T3 thread; tick sends agent stages (superseded, see decision_log_v1.md)

## L09 — Prompts and report schemas are ours and toolchain-agnostic

Stage prompts and report schemas are declared per stage in the pipeline (L18);
the spec is just the artifact of an alignment stage, not a fixed format. gsd (or
any toolchain) runs inside an `agent` stage prompt and never owns lifecycle
state; only reported artifacts drive transitions. The toolchain's own docs (gsd
`ROADMAP.md`, `.planning/`) belong to the target project and may live in the
target repo, committed on the task branch; the code-factory repo never holds
them for other projects. Reason: no coupling to toolchain internals. Unverified,
check before the first dogfood run: `/gsd-discuss-phase` and `/gsd-plan-phase`
may need a phase in the target's `.planning/ROADMAP.md`, so a target without one
needs a one-time bootstrap; parallel tasks editing the same `ROADMAP.md` and
`STATE.md` will collide at rebase (convergence files), so the prompt or workflow
must avoid touching them; what `/gsd-quick` commits into the worktree is
unverified; `/gsd-verify-work` is conversational, so unattended verify uses the
`gsd-verifier` agent. Operator decision (2026-11-06).

## L10 — Container from day one

Agents never run on the operator's host. One Docker image `factory` runs
`t3 serve` + claude + codex + gsd-core (pinned) + git + uv + code-factory,
linked into the operator's T3 as an environment. Worktrees, task store and agent
sessions live only inside it; secrets are passed in explicitly. Code leaves the
container only as pushed branches. Reason: agents run unattended with bypass
permissions; a worktree isolates git, not the machine. Operator decision
(2026-11-06): no saving on infra and monitoring.

## L11 — Monitoring baseline: structured logs + status + Telegram alerts (superseded, see decision_log_v1.md)

## L12 — Final review via draft PR on GitHub

At the `publish_pr` stage the runner pushes `cf/<task>` and opens a draft PR
against the target's base branch, carrying every artifact the stage consumes (by
default spec, verifier verdict, verify output, cost). The target repo's CI is an
extra gate. The operator merges; code-factory never merges. Reason: review from
any device, CI as a second gate. Operator decision (2026-11-06).

## L13 — Task store lives outside the target repo (superseded, see decision_log_v1.md)

## L14 — Prompt templates use stdlib `string.Template` (superseded, see decision_log_v1.md)

## L15 — Runtime dependencies: pydantic + pyyaml (superseded, see decision_log_v1.md)

## L16 — M1 gap resolutions (superseded, see decision_log_v1.md)

## L17 — `init` creates the T3 project (O10) (superseded, see decision_log_v1.md)

## L18 — Lifecycle is a yaml stage pipeline (superseded, see decision_log_v1.md)

## L19 — Watchdog: code checks and a closed runbook (superseded, see decision_log_v1.md)

## L20 — MVP scope and build order (superseded, see decision_log_v1.md)

## L21 — Phase 1 lifecycle-rewrite simplifications (superseded, see decision_log_v1.md)

## L22 — Phase 1 representation choices (superseded, see decision_log_v1.md)

## L23 — Phase 2 client gap resolutions (superseded, see decision_log_v1.md)

## L24 — Phase 3 full-tick resolutions

Logs D-01..D-16 of `.planning/phases/03-full-tick/03-CONTEXT.md`, the planner
choices of plans 03-01..03-13, the two operator checkpoint outcomes (03-10,
03-12) and the facts that probes and tests found. Amendments are named per item:
L08, L18 (ROADMAP SC1 wording), L22, L23.

**Run identity and leases**

- **Intent first (D-01).** At dispatch the runner saves the lease before it calls
  `send`: key `<stage>:<attempt>`, `baseline_run_id` from `show()`, `sent_at`
  null. Then the IDE call, then `RunProgress` fills `agent_run_id`, `sent_at`,
  heartbeat and the facts (`RunFacts`: thread, branch, worktree, base sha, PR
  url and state) with `save_task` and no journal line, because a fact is not a
  transition. A crash between the two is reconciled by the next tick: a lease
  with `sent_at` null re-runs `start`, which adopts a changed
  `latest_run_id` and sends again only when it is unchanged; `find_thread`
  before `start_thread` and `ThreadBranchTaken` adoption make thread creation
  replay-safe. This breaks "state only after the operation" for the intent
  record only. `AgentIDEOutcomeUnknown` and `AgentIDEUnavailable` leave the
  lease for the next tick; `project add` left `MUTATING_OPERATIONS` (its
  timeout is `AgentIDEUnavailable`, safe to repeat). `RunLease` is persisted in
  every `task.yaml`: costly to change. Closes debt
  `2026-11-09-t3-outcome-unknown-has-no-consumer`.
- **Run id is the lease key (D-02).** `run_id = <stage>:<attempt>` with the
  attempt task-wide (`next_run_id` is attempt + 1), so every dispatch has a
  unique id; `Dispatch` rejects any other key. `StageDone`, `RunFailed` and
  `RunProgress` carry it and lifecycle raises `IllegalTransitionError` on a
  stale, replayed or late event, so a failure never counts twice. Closes debt
  `2026-11-09-stage-events-carry-no-run-id`. `BudgetExceeded` checks no run id:
  it is a runner decision about the task.
- **Failed run goes back to `queued` (D-03), amends L22.** L22 said
  `RunFailed` keeps the running state; now `RunFailed` with attempts left
  returns the task to `queued` at the same stage with `Task.not_before` (backoff
  end, computed by the caller as `base_seconds * 2^(failures-1)` capped at
  `max_seconds`, so lifecycle holds no clock). `Dispatch` clears it and numbers
  the next attempt. Exhausted attempts end `failed`. L22 counting rules are
  unchanged. Closes debt `2026-11-06-run-failed-redispatch-gap`. Costly:
  persisted `Task` field. `Task.attempt` is advanced at each dispatch, no
  longer at `RunFailed`.
- **Run dirs.** `runs/NN-<stage>/`, numbered task-wide, one per dispatch. Files
  by kind: `prompt.md` (every kind), `report.json` and path copies
  `<field>-<name>` (agent), `command.started`, `pid`, `verify.log`, `exit_code`
  (command). A start that cannot proceed leaves no run dir.

**Executors**

- **Protocol, amends the ROADMAP SC1 and L18 two-method wording.** L18 and SC1
  named `start(task, spec) -> RunHandle` and `poll(handle)`. A `StageExecutor`
  has `prepare` (validate and name the run intent, raising `StageSetupError`
  before any write), `start`, `poll`, `cancel` and `workdir` (the cwd whose
  Claude transcripts are priced to the task). Executors return typed results
  (`Started`, `Running`, `Finished`, `RunError`) and never write task state;
  tick applies every event through `lifecycle.transition`. The handle is the
  `RunLease` as in L18.
- **Registry and imports.** `build_executors` is a closed dict over `StageKind`
  (a test asserts the key set). `stages` never imports `task_store`, lifecycle,
  tick, cli, operations, pipeline, render or any client; `tick` never imports
  clients, cli or operations; `health` imports only `models` and what it needs
  from the standard library (L18 contracts built; 9 import-linter contracts).
  `Collaborators(ide, code_host_for, source_control, environ, usage,
  gsd_version)` is the composition seam; `cli.py` builds the real ones, tests pass
  fakes.
- **Source control port, amends L23 "Git has no port".** `ports.SourceControl`
  (`fetch_base`, `rebase_in_progress`, `rebase`, `continue_rebase`,
  `abort_rebase`, `commit_leftovers`, `push`, `clean_up`) with neutral
  `SourceControlError` and `PushRejected` in `ports.py`. L23 said `GitError` and
  `PushRejected` live in `clients/git.py`: they do not; the client raises the
  port errors. `FakeSourceControl` records calls; the contract scenarios run on
  the fake and on real git repos. `fetch_base` is new because the rebase
  executor must keep the base ref fresh (L23: the client does no fetch).
- **Usage port.** `ports.UsageSource` (`usage_for(cwd, since)`,
  `usage_since(since)`) returns `TokenUsage` records; `UsageFormatError` is the
  port error. `clients/claude_usage.py` and `clients/gsd.py` are the two real
  clients.
- **Agent executor (D-07).** Poll maps a thread to one `TurnState` with a pure
  function, then acts once: busy gives `Running` with the thread heartbeat;
  idle with a valid report gives `Finished`; idle without one sends a single
  nudge ending in the report command and records `nudged` on the lease; idle
  again gives `RunError("no report after nudge")`, which counts an attempt.
  A failed thread is `RunError("agent run failed")`, a vanished one
  `RunError("thread not found")`. An older idle run is never read as ours; poll
  adopts the latest run when the lease has none but never the baseline run.
  `TurnState.FAILED` has the value `run_failed` because the status-name AST guard
  rejects the literal `failed` in `stages/`.
- **Command executor (D-04).** `start` writes `command.started`, spawns
  `sh` with a fixed wrapper script, writes `pid`; the operator command is a
  positional parameter of the wrapper, never spliced into it. Output goes only
  to `verify.log`; `exit_code` is written atomically by the wrapper; `poll` only
  checks whether it exists (heartbeat = log mtime). The wrapper runs a failing
  command once more (flaky retry, v0 §11) and the log keeps both outputs split
  by `--- retry ---`; `exit_code` is the second run's. A failed `cd` gives 127.
  The child env holds only PATH, HOME and LANG. The evidence tail is the last
  4000 characters, redacted with the container secrets before clipping. `start`
  never relaunches when any marker file exists (re-attach after a crash); a
  failed spawn removes `command.started`. The process is started with
  `posix_spawnp` and `setpgroup=0` because this interpreter raises
  `NotImplementedError` for `setsid`; `cancel` signals the whole group named by
  the pid file (debt `2026-11-09-detached-spawn-has-no-new-session`).

**Reports and prompts**

- **Report writes the artifact only (D-05).** `report` reads `task.yaml`
  read-only, checks stage and run against the live lease, validates against the
  stage model, copies `path` fields and writes `report.json` atomically. It
  never writes `task.yaml` and never takes the lock. A report file over 1 MB or
  a copied file over 10 MB is rejected; a path field must resolve (symlinks
  included) inside the task worktree, or inside the live run's verifier session
  worktree. All checks run before the first copy, so a rejection leaves the run
  dir empty. The store owns every other runner-written file through typed
  methods (`artifacts/<name>.json`, `feedback/<stage>.md`, `questions.md`,
  `answers.md`, `review.md`, `STOP`, `last_tick_at`), each atomic.
- **Questions (D-06).** `StageReport` gains an optional `questions`, and the
  names `outcome` and `questions` are reserved in produces fields (derived from
  `StageReport.model_fields`). Outcome `questions` writes `questions.md` from
  it. A thread waiting for an answer with no report uses `last_message` plus the
  thread link, and a waiting thread finishes with the agent's own text only when
  its report outcome is `questions`. `answer --file` appends a dated block to
  `answers.md`, writes `feedback/<stage>.md` and requeues the task (L22).
- **Prompt rendering (D-08).** Every agent message ends with a single runner
  appended `When done, run:` block carrying the exact report call, so the four
  shipped prompts carry no report line of their own. Consumed artifacts render
  as a yaml block (declared key order, literal blocks for multi-line text,
  `outcome` and `questions` dropped); `path` fields render as the absolute store
  path. `brief` is raw text. Built-ins stay `$produces_schema`, `$feedback`,
  `$task`. Rendered messages and PR bodies are redacted with the container
  secrets before `prompt.md`, `review.md` and the IDE call, which proves the
  "rendered prompts never hold a token" half of ROADMAP SC4 deferred by L23. No
  defensive rules about `ROADMAP.md` or `STATE.md` in prompts (operator).
- **Numeric bounds and first stage.** `produces.fields` accepts `minimum` and
  `maximum` on `int` and `float` (enforced by the built model); the default spec
  declares `ambiguity` 0-1. The loader requires the first stage to be
  `kind: agent`, because a non-agent first stage has no worktree yet.
- **PR body (D-12).** `pr_body.md` is a `string.Template` file (L14), shipped
  default, overridable in `<tasks_dir>/templates/`, pinned under the publish
  stage's name in the task's `pipeline.yaml` and validated at load against the
  consumed artifact names plus `$task`, `$cost`, `$attempts`. A publish stage
  that consumes fewer artifacts than the shipped body names needs its own
  template. Proof is runner evidence only: the `verify_log` exit code and tail;
  the verdict is labelled "reviewer verdict". The body is saved as `review.md`.
  `publish_pr` order: leftovers, `push` (`--force-with-lease`), `find_pr` (an
  open or changes-requested PR is reused) before `create_draft_pr`,
  `PrAlreadyExists` treated as found. Amended 2026-11-10 (plan 03-19, review
  WR-05; 03-19 checkpoint, option-c): destructive git runs only on the branch the
  runner chose. Before `push`, merge cleanup (`branch -D`, `push --delete`,
  `worktree remove`) and the verifier release, the branch must equal
  `cf/<id>-<slug>` (verifier session: `cf/<id>-<slug>-<run dir>`); otherwise
  `ForeignBranchError` (a `SourceControlError`) is raised before any git call and
  handled as before: a counted setup failure or run error at publish, a logged
  `cleanup failed` with the task kept at the gate at merge, a logged `verifier
  worktree left behind` at release. The worktree is bound to the guarded branch
  inside the git client, with no config key: `clean_up` refuses a path that
  `git worktree list --porcelain -z` does not show as a linked worktree on that
  branch (the main worktree and a detached head are refused, an unregistered
  path skips only the remove step), and `push` requires the worktree HEAD on the
  pushed branch. Residual: a worktree left detached (mid-rebase) waits for a
  human.
- **Feedback and answers.** Feedback is written only when a failure schedules a
  retry, so an exhausted task leaves no stale feedback for a later `retry`. A
  re-attached start reads `prompt.md` instead of re-rendering, so the resent
  text equals the saved intent. A `ThreadNotFound` while preparing is "stage
  cannot start": the task stays queued. `reject --notes` feeds
  `feedback/<target stage>.md` as well as the brief. Amended 2026-11-10 (plan
  03-16, review WR-03): every classified `prepare` failure (`StageSetupError`,
  `ThreadNotFound`, any `AgentIDEError` after the transient ones) applies the new
  queued-only `SetupFailed` event: the stage attempt is counted, `last_error` is
  set, backoff starts, and the task is `failed` when attempts run out; the
  journal reason is `stage cannot start`. A backed-off task takes no dispatch
  slot. This amends the L22 rule that only failed runs count attempts. A
  transient `AgentIDEUnavailable` in `prepare` still changes nothing.

**Rebase, order and final gate**

- **Rebase drives the agent on conflict (D-09), amends L08 and STAGE-04.** L08
  said non-agent stages do not use the thread, and STAGE-04 and v0 §8 said a
  conflict is `blocked` at once. Now `Conflict(files)` leaves the rebase in
  progress, sends one "resolve these files" message to the task thread through
  `AgentIDE` and, when that turn ends (idle or waiting), the runner calls
  `continue_rebase`. Refinement: the turn ending, not an agent report, ends the
  turn, and `continue_rebase` (which refuses while markers remain) decides.
  `Conflict` again resends with `rounds + 1`; at `max_attempts_per_stage` the
  executor calls `abort_rebase`, ends `needs_human` with the files in
  `questions.md`, and the branch is kept. If the rebase is no longer in progress
  when the turn ends (crash after continue or abort), poll returns `RunError` and
  the stage re-runs; a fresh rebase onto the same sha is a no-op. The conflict
  turn reuses the `agent_run` primitives of the agent executor. A clean rebase has no
  turn: its first poll finishes it, and the base sha comes from `Started.facts`
  saved into `task.base_sha`. Pipeline yaml is unchanged. Costly: hybrid
  executor and an L08 exception.
- **Default order (D-10).** `discuss -> plan -> implement -> rebase -> verify_cmd
  -> verify_review -> review`. Verification always runs on rebased code, so no
  `verified_base_sha` comparison exists and the field was removed (T-0018); a
  legacy `verified_base_sha: null` is accepted and dropped on load, a non-null
  value is rejected. The base can still move during `verify_review`; the human merge
  catches that. The L18 default-pipeline sentence is amended to this order.
- **PR at the final gate (D-11).** A task waiting at a publish stage with a
  `pr_url` is polled each tick through the pure `pr_event`: merged -> `approve`,
  closed unmerged -> `cancel`, changes requested -> `reject` whose feedback is a
  fixed pointer ("Reviewer requested changes on <pr_url>; read the review
  comments with gh and address them"), open -> state recorded once. A state equal
  to `Task.pr_state` produces no event, so a PR that stays in changes requested
  cannot reject twice. Merge runs `clean_up(checkout, worktree, branch)` first and
  only then finishes the task; a `SourceControlError` keeps it waiting and
  retries next tick (amended 2026-11-10, plan 03-19, review WR-05: cleanup runs
  only on the runner-chosen branch, and `ForeignBranchError` is such an error;
  see the D-12 publish item above); a merge that does not end the pipeline queues the next stage
  without cleanup; a merged task with no worktree or branch finishes without
  cleanup. A `CodeHostError` leaves that task alone. Known gap: a second change
  request on the same PR is not seen (debt
  `2026-11-09-pr-second-change-request-undetected`); the PR body is not
  refreshed on a re-publish (debt `2026-11-09-pr-body-not-updated-on-republish`).

**Cost and budgets**

- **Cost is tokens times configured price (D-13).** `factory.yaml` `prices` maps
  model to USD per 1M tokens (`input`, `output`, `cache_write`, `cache_read`).
  The token source is the Claude transcripts in the container (the probe below),
  read by `ClaudeUsageReader`: assistant lines with a usage block, filtered by
  cwd (`usage_for`, the executor's `workdir`) or not (`usage_since`),
  deduplicated by `message.id` with the last line winning, subagent transcripts
  included. The reader keeps ids, model, timestamp and counts only. A usage line
  that does not validate or has no timestamp is skipped and logged as one
  `transcript usage line skipped` warning with file and line, no content;
  half-written non-JSON lines are skipped and counted in one warning. Tick reads
  usage once per tick before any write; an unpriced model or unreadable usage
  refuses the tick and leaves the store byte-identical. Because the day figure
  covers every Claude session in the container, `prices` must list every model
  that appears there, interactive sessions included. Cost per run is passed to
  `StageDone` and `RunFailed` (rounded to 6 decimals) and to the journal
  (`JournalEntry.cost_usd`, nullable, old lines still parse). Never an agent
  reported number. A transcript fixture is derived, not recorded (debt
  `2026-11-09-claude-transcript-fixture-derived`, must). Amended 2026-11-10
  (plan 03-17, review CR-02): the reader drops assistant records whose four token
  counts are all zero (`<synthetic>` included), so they are never priced and
  never refuse the tick; a record with any real count is still priced and an
  unpriced model with real tokens still refuses. Amended 2026-11-10 (plan 03-18,
  L25): usage is read per agent provider; the "token source is the Claude
  transcripts" sentence now describes one provider's reader.
  Amended 2026-11-16 (T-0047): a malformed usage line, foreign or own, is
  skipped and logged instead of refusing the tick; an own-session line is then
  not charged (accepted under-count).
- **Budget rules.** `per_task` compares `>=` the task's cost plus in-flight
  cost: a queued task fails without dispatch; a running one is cancelled before
  its poll result is read, even if the run just finished, and fails with
  `task budget <n> USD reached`. Amended 2026-11-10 (plan 03-16, review WR-01):
  poll first. `Finished` and `RunError` are applied with the run cost, and the
  `TASK_BUDGET` decision then fails the task at dispatch; only a `Running` poll
  is cancelled and failed, and a `Deferred` poll waits a tick. The warning says a
  `retry` needs a higher `budget_usd.per_task`. A day at `per_day` skips every dispatch with
  reason `daily_budget` while running work continues. Amended 2026-11-12: `per_day` is
  optional and unset by default; unset means no daily cap, no `daily_budget` skip and no
  day-level `budget_breach` alert. Amended 2026-11-12 (operator): `per_task` is optional and
  unset by default too; unset means no per-task cap, no `task_budget` skip or fail and no
  per-task `budget_breach` alert. With both unset nothing caps paid-API spend; set them in
  `factory.yaml` to cap it. Skip reasons are checked
  in the order `daily_budget`, `task_budget`, `backoff`, all before the WIP,
  stage-cap and `max_running` rules; a backed-off task takes no slot.
  `BudgetExceeded` works from `queued` and `running`. A `retry` of a task whose
  cost is already at `per_task` fails again until the operator raises the budget.
  The `>=` comparison exists in lifecycle and in `health` because lifecycle may
  not import health (debt `2026-11-09-budget-limit-compare-lives-twice`).
  Dry-run (`plan_tick`) calls `decide_dispatches` with the day budget off and
  reads no usage.
- **Usage-limit pause deferred (D-14).** No text detection against unseen
  output. A limit hit is a normal stalled or failed run (counted attempt,
  backoff). The global-pause half of TICK-08 leaves Phase 3; debt
  `2026-11-09-usage-limit-pause-deferred`, trigger: first real limit hit.
  Amended by L44: a typed rate_limit hit now pauses dispatch and requeues without an attempt.
- **Red-base check deferred (D-15).** TICK-09 leaves Phase 3 for
  `docs/ideas/2026-11-09-red-base-check.md`: the pipeline cannot express
  "failed command -> blocked". A red base makes `verify_cmd` fail every attempt,
  the verify -> implement loop is bounded, and the task ends `failed` with the red
  output in `last_error`.
- **Health.** One pure `health` module (L18, ROADMAP SC6): stall when the
  heartbeat is older than `stall_timeout_minutes`, stage timeout from
  `stage_timeout_minutes`, backoff, run and day cost, budget compares. It takes
  parameters only and holds no clock. Tick checks health only on a `Running` poll
  result, after the lease progress is saved; a stalled or timed-out run is
  cancelled through its executor first.

**Tick**

- **Order.** STOP present (log, write `last_tick_at`, no lock, no change);
  load config; gsd pin check; lock; load tasks; log unreadable tasks; spend
  snapshot; reconcile every run in flight (with health); publish gates; STOP
  re-check (results already saved stay, dispatch is skipped); decide dispatches;
  budget failures; dispatch; `last_tick_at`. Refusals (config, gsd pin, unpriced
  model, unreadable usage) happen before the first write. A missing gsd install
  counts as a mismatch; no pin means no check. Unreadable tasks are logged as
  `task unreadable` on every tick.
- **Runner-owned stages settle first (03-13).** A tick step settles rebase,
  command and publish stages before the repeat-tick no-op check, because their
  poll finishes on the next tick by design. "Tick twice changes nothing" holds
  when the task rests on an agent run or a gate.
- **Errors.** Transient IDE errors (unavailable, outcome unknown) leave the lease
  for the next tick. Permanent per-run errors (`ThreadNotFound`,
  `SourceControlError` including `PushRejected`, `CodeHostError`,
  `ProcessStartError`, `StageSetupError` after the intent save) become
  `RunFailed` with backoff. Anything else propagates. Amended 2026-11-10 (plan
  03-16, review CR-01): a bare `AgentIDEError` is a permanent run error, listed
  after the transient subclasses so those stay transient. Anything else no longer
  unwinds the tick: reconcile, the PR gate and dispatch are isolated per task; an
  unexpected exception logs `task step failed` with the task id and a traceback,
  writes no state and leaves the other tasks running. `AssertionError` still
  propagates. The unclassified error therefore repeats every tick (debt
  `2026-11-10-unclassified-tick-error-not-counted`). Amended 2026-11-16
  (T-0046): after logging, the handler reloads the task; if it still holds the
  lease the step held (or the lease the step created), the crash becomes
  `RunFailed` with backoff, built from the reloaded task so saved progress is
  kept, and counts toward `max_attempts_per_stage`. With no such lease it is
  logged only (`task step failure not counted`). A failure to record the crash
  logs `task step failure not recorded` and the tick continues.
- **Logs (OBS-02).** Every task line carries stage and attempt; every line
  between a dispatch and its run end carries `run_id`; agent dispatch and finish
  lines carry `thread_id` (the verifier's own thread on a verifier stage);
  run ends carry `cost_usd`. Prompts, reports, command output and secrets never
  appear in a record (asserted over the scripted run); the only store file that
  holds a container secret is the operator's own `brief.md`. No new `LOG_FIELDS`
  keys beyond the allowlist plan 03-01 set up. Amended 2026-11-10 (plan 03-16,
  review CR-01): the JSON formatter adds a `traceback` key when a record has
  `exc_info`; it is not a `LOG_FIELDS` extra. Extras outside the allowlist are
  still dropped. Amended 2026-11-13 (T-0017): `worktree`, `base_ref`,
  `base_sha`, `operation`, `error`, `matches` and `session_id` (the T3 auth
  session id, not the token) joined `LOG_FIELDS`;
  `tests/test_architecture.py` fails when a literal `extra=` key is missing
  from it.

**Operator commands**

- **`answer`, `reject`, `stop`, `start`.** `answer --file` as D-06. `stop` and
  `start` create and remove the `STOP` file without loading config or taking the
  lock, and are idempotent. `reject` writes the brief notes and the feedback
  file only after the pure transition succeeded.
- **`retry` target (03-10 operator decision, option-b "failed stage, counters
  reset").** `retry` sends a failed task to the stage that failed, not to the
  first stage, with `stage_attempts` `{}`, `attempt` 0, no lease, no
  `last_error`, no `not_before`. This replaces the A-1 first-stage target kept
  by L22 and v0 §6, and closes the STATE.md Phase 3 open `retry` item.

**Verifier session (03-12 operator decision, option-a "fresh verifier thread per
verify run"), amends L08**

- `t3 thread send` has no model flag (probe below), so one thread cannot change
  model per stage. A stage with `verifier: true` (an `agent` stage only; the
  loader rejects it elsewhere; the default pipeline marks `verify_review`) runs
  in a fresh T3 thread started with the `factory.yaml` `verifier:` block
  (`provider`, `model`), in its own worktree branched from the task branch
  (`<task branch>-<run dir>`), recorded on `RunLease.session`
  (`thread_id`, `branch`, `worktree`). The worktree and branch are removed when
  the run ends, is cancelled or errors; cleanup is best effort (a
  `SourceControlError` logs `verifier worktree left behind` and the verdict still
  applies; debt `2026-11-09-verifier-worktree-leftovers-have-no-sweeper`). L08
  now reads: a task owns one implementer thread, plus one short-lived verifier
  thread per verifier run. A verifier run returns empty facts, so `Task.thread_id`,
  branch and worktree stay the implementer's.
- `prepare` refuses with `StageSetupError` (nothing changes, logged `stage cannot
  start`) a missing `verifier:` block, a verifier equal to `t3` provider and
  model when both exist, and a task without a branch. A verifier lease without a
  session is `RunError("verifier session missing")`. Amended 2026-11-10 (plan
  03-16, review WR-03): the `prepare` refusals are no longer "nothing changes";
  they apply `SetupFailed` (attempt counted, `last_error`, backoff, `failed` when
  exhausted, see Feedback and answers). Amended 2026-11-10 (plan 03-17, review
  WR-09): a `verifier: true` stage must produce a required bool field `goal_met`
  (a loader rule), and an `ok` outcome with `goal_met` false is a validation
  error on both report paths (the `report` command and the agent poll), so the
  agent sees it in the same turn; tick still trusts `outcome`. So a pipeline that uses the
  default `verify_review` needs `verifier:` in `factory.yaml` (v0 §9). The
  `verifier:` block replaces nothing in config: it is the per-run model for
  every `verifier: true` stage. I05 stays deferred (per-stage `agent:` fields).
  Interim verifier is still a fresh Claude session on another model (debt
  `2026-11-06-codex-verifier-deferred`).

**Readings the plans took and flagged**

- **TICK-10, "marks failed".** A malformed `task.yaml` is reported `failed` in
  `status` (under `errors`) and logged at error level every tick, but the file
  is never rewritten, because STORE-05 says it is never defaulted and a task
  with no valid model cannot be transitioned. This is an ASSUMPTION flagged in
  plan 03-11; the operator can overrule it.
- **TICK-03, "interrupts".** t3 0.1.7 has no interrupt, so a stalled or
  timed-out run is cancelled by the executor's `cancel` hook (a log line for an
  agent run, a process-group signal for a command run) and counted as a failed
  attempt; the old turn may still run while the stage is re-dispatched.
- **TICK-04, "thread archived".** Not possible in t3 0.1.7 (no archive command).
  A merged task is finished after cleanup and an info line notes that.
  (Superseded by L29: t3 0.1.9 archives through its MCP endpoint and the runner
  archives the thread of a task that ends.)
- **Rebase conflict turn (D-09 refinement).** See the Rebase item above.
- **Dry-run reads no usage.** `tick --dry-run` plans with no usage read and
  writes nothing, `last_tick_at` included. It honours STOP (prints `tick stopped:
  STOP present`) and applies the day-budget skip from the last tick's
  `day_spend.json` (amended by T-0018).
- **D-16.** The three gsd unknowns (does `discuss` / `plan` need a phase in the
  target `ROADMAP.md`; do parallel tasks collide on `ROADMAP.md` / `STATE.md`;
  what does `/gsd-quick` commit) are probed by the SC7 real run (plan 03-15),
  not by a prior spike. Surprises become tech debt and fix the prompts; targets
  other than code-factory stay out of scope until Phase 5.

**Facts found by probes and tests**

- `t3 thread send` takes no model flag. t3 0.1.7 has no interrupt command and no
  `thread archive`.
- Claude transcripts under `~/.claude/projects/` carry per-message token usage
  (`usage` block with input, output and cache counts), keyed by the session
  `cwd`; a message id can repeat across lines, hence the dedupe (last line
  wins). They include subagent transcripts. The installed gsd version is the content
  of `~/.claude/gsd-core/VERSION`.
- A command's child env holds PATH, HOME and LANG. `make verify` is retried once
  inside the wrapper, not by tick, so a flaky failure costs no attempt.
- Stall, timeout and nudge handling show that the agent executor cannot
  interrupt a run; the budget cancel has the same limit.

Reason: smallest mechanism for each point (operator priority: simplicity,
maintainability, low coupling); every amendment is named so the earlier entry is
read together with this one. Operator decisions (2026-11-09 discussion;
checkpoints in plans 03-10 and 03-12).

## L25 — Token usage is read per agent provider (superseded, see decision_log_v1.md)

## L26 — Phase 4 watchdog, alerts and debt feeder resolutions

Logs D-01..D-21 of `.planning/phases/04-watchdog-alerts-and-debt-feeder/04-CONTEXT.md`,
the planner choices of plans 04-01..04-04 and the live check outcome. Amends
L11, L19, L23 and the v0 §7 alert line; each amendment is named below, read
this entry together with the earlier one.

Alerts:

- **Watchdog is the only sender (D-01).** It derives alerts from the store
  state on every run. `tick` never names `Notifier` (two architecture tests).
  Amends the v0 §7 line that put alert emission in tick. Alerts keep working
  when tick is dead.
- **Shared delivery (D-02).** `alerts.py` holds the typed `Alert`, its
  rendering and `deliver(alerts, notifier, ledger)`. It imports models and
  ports only. A new channel is a new `Notifier`; no emitter registry, no
  channel list in yaml. A test pins which modules may import `Notifier`.
- **Ledger and keys (D-03).** `<tasks_dir>/alerts.jsonl`, append-only, written
  only by `alerts.py` under an exclusive flock, outside task directories (L03).
  Key = task id + stage + status + the time the task entered that state; a
  failed -> retry -> failed task alerts again, a repeated run does not.
- **Send then record (D-04).** At-least-once: a crash between send and record
  may repeat one message, never lose one. A failed send is retried on the next
  run up to `alerts.max_send_attempts` (default 5); then one error line and no
  more retries. The ledger keeps attempts and last error.
- **Text (D-05).** Two lines: the subject (200 chars), then
  `<stage> <status>: <evidence>` (evidence 300 chars, ellipsis; no stage or
  status for a watchdog alert). The Telegram client sends HTML: the subject
  bold, file names in code spans (a bare `spec.md` is linked as a domain),
  URLs left tappable. No recovery messages, no template. The
  `code-factory show <id>` line was dropped after the first live run: the task
  id is already in the subject and the command needs the container wrapper.
  Resolves debt `2026-11-09-telegram-no-length-cap`.
- **Events (D-06).** Waiting at a human gate (PR link at the final gate),
  blocked (question), failed (`last_error`, including an unreadable
  `task.yaml`), budget breach, tick silence. Amends L11: the global-pause alert
  is dropped, there is no global pause after Phase 3 D-14.
  Amended by L44: the usage-limit pause and its alert are back.
- **Optional alerts (D-07).** No `watchdog:` block uses the built-in L19
  defaults. No `alerts:` block disables delivery: the watchdog logs an error per
  undeliverable finding and does not exit nonzero for that alone. Operator risk
  accepted: findings then reach only the log. The token is `TELEGRAM_BOT_TOKEN`,
  never yaml; a missing token is "undeliverable", not a failed attempt.

Checks and runbook:

- **Nine checks (D-08).** `tick_silent`, `run_stalled`, `stuck_in_state`,
  `retry_loop`, `thread_missing`, `wip_over_cap`, `budget_breach`,
  `t3_unreachable`, `disk_low`. Each finding is
  `{check, task, observed, threshold, source}`. Amends the L19 check list: no
  stale-tick-lock check (the `flock` is released by the kernel when tick dies)
  and no red-base check (Phase 3 D-15). The set is closed code; thresholds and
  actions come from `watchdog.checks`.
- **run_stalled (D-09).** No threshold key of its own: it calls
  `health.run_health` with the existing stall and stage timeouts. Action
  `run_tick`; a finding that survives the tick is alerted. Amends the L19
  sample yaml (`run_stalled: threshold_minutes`).
- **retry_task dropped (D-10).** Closed actions are `alert` and `run_tick`.
  The operator `retry` resets attempts, so an automatic retry is an unbounded
  fail-retry loop that spends budget. Amends L19 and ROADMAP SC2.
  Reversibility: reversible, re-adding is one action function plus a hard
  per-task bound.
- **No task writes (D-11).** Actions never write task files: `run_tick` runs
  the tick command, `alert` calls `deliver`. The store-unchanged test replaces
  tick with a fake runner, so it proves the watchdog's own writes.
- **Budget figures (D-12).** Tick writes `<tasks_dir>/day_spend.json`
  `{day, usd}`; the watchdog reads it with `Task.cost_usd`, so it needs no usage
  client or price table. It reuses `health.is_over_day_budget` and
  `is_over_task_budget`; no third copy of the compare.

Scheduling and secrets:

- **Daemon (D-13).** `code-factory daemon` runs tick and watchdog as
  killable subprocesses on `tick.every_minutes` and
  `watchdog.check_every_minutes`, inside the container, started by the
  entrypoint; `t3 serve` stays the main process. Answers the L19 open question
  "how `check_every_minutes` is registered" and the ROADMAP spike row. Amends
  L19 "run by an external scheduler": the scheduler is the daemon, still a
  separate process from tick, so the watchdog still reports a dead tick.
  Rejected: shell loops (no timeout, the flock would defeat `run_tick`), host
  cron or systemd (host may sleep), T3 scheduled task (unverified).
- **Token scoping (D-14).** `telegram_token` is a container secret. The
  `factory-daemon` start script exports it into the daemon only; watchdog runs
  receive it, tick runs have it stripped, `t3 serve`'s environment never has
  it. Residual (L10): agents run as the same uid and can read
  `/run/secrets/telegram_token` and `/proc/<daemon pid>/environ`, as they can
  read `claude_token` and `gh_token`. A real boundary needs a separate uid or
  service for the alert sender (not decided).

Debt feeder:

- **Inside tick (D-15).** Only the runner creates tasks; the feeder runs after
  reconcile and before dispatch, under the tick lock.
- **Idle (D-16).** Feed when no task is `queued` or `running`. Tasks waiting at
  a gate or review do not block feeding. A fed task is queued, so the next tick
  does not feed again; a feature queued later is dispatched first
  (`decide_dispatches`).
- **Key (D-17).** The repo-relative path, forever. `Task.source` is a persisted
  `task.yaml` field (the model forbids extra keys, so removing it later is
  costly). Done, failed and cancelled tasks keep their path out of the feed;
  only the operator re-queues an item by hand.
- **Priority (D-18).** `debt_feeder.prefer: severity | effort` (default
  `severity`); then the other key, then oldest `Date`. Severity blocker > must >
  nice, effort low before high.
- **Read at the base (D-19).** After `fetch_base` the backlog is listed and read
  at the sha `fetch_base` returns, not at the ref name and not in the working
  copy. Amends L23: the port guardrail allowed `SourceControl.list_files_at_ref`
  and `read_file_at_ref` because a caller now needs them; both have fakes and
  contract tests.
- **Lenient parsing (D-20).** `source_glob` (default
  `docs/tech_debt/active/**/*.md`) and the field labels are configurable. A
  missing field sorts last for that key; an unreadable file is skipped with a
  log line. `debt_feeder.gate` is gone (L21); `enabled` stays.
- **Effort (D-21).** `Effort: low | high` is a new field in the debt template;
  existing items have none and sort last. Trigger-gated items without a field
  can eventually be fed; the control is a narrower `source_glob`.

Port growth under the L23 guardrail: `AgentIDE.ping` (t3 probe) and the two
`SourceControl` read methods above.

Planner choices of plans 04-01..04-04:

- **Module split.** `watchdog_checks.py` is pure (closed check set, findings,
  task events) and imports the lifecycle read predicates (`needs_human`,
  `waiting_at_pr_gate`, `tasks_at_review_gate`); `watchdog.py` is the shell and
  reads the store only through a reader-only `StoreView`; its one write is
  `alerts.jsonl`. `health.whole_minutes` is the shared minute rounding.
- **Config.** `tick: {every_minutes, timeout_minutes}` (2 and 30); the
  watchdog child timeout is `tick.timeout_minutes + 10` because it may run one
  tick. The daemon reads `factory.yaml` once at start; a change needs a restart.
  The first watchdog run is one interval after start. One thread per job.
- **Keys.** `t3_unreachable` and `disk_low` are keyed by UTC day (one message
  a day while the outage lasts); `wip_over_cap` by the sorted task ids at the
  gate; tick silence by `last_tick_at`, or `tick_silent:never` when none exists;
  an unreadable `task.yaml` by directory and a hash of the load message.
- **Definitions.** `stuck_in_state` covers queued and running only (waiting,
  blocked and failed alert on entry; held is the operator's park). `retry_loop`
  is a not-finished, not-failed task with a stage at `max_attempts_per_stage`.
  Per-task `budget_breach` skips failed tasks (they alert as failed).
- **Probes.** The t3 probe is `t3 thread list --project=<checkout> --json`,
  verified offline against recorded fixtures; skipped with an info log when
  `target.checkout` is unset. `disk_low` checks the task store and the checkout.
- **Feeder.** Title is the first `# ` heading else the file stem; priority 2;
  journal reason `fed from backlog`; items over 20000 chars are skipped; no feed
  while a task directory is unreadable; the pipeline is resolved before git is
  touched.

Consequences:

- Debt filed: `2026-11-10-invalid-config-silences-alerts` (an invalid
  `factory.yaml` leaves the watchdog without alerts), `2026-11-10-daemon-death-undetected`
  (a dead daemon is seen by nobody), `2026-11-10-feeder-reads-every-item-each-idle-tick`.
- The image does not contain code-factory until DOG-01 (Phase 5); until then
  the operator installs a build and runs `make factory.daemon`.
- Deferred: bounded `retry_task`, recovery messages, alert templates and
  channel lists, content-hash keys, host timers, HB-01, TG-01, dropping cost
  tracking (idea `2026-11-10-drop-cost-tracking`).

Live check (plan 04-05 Task 1), NOT run: the operator replied verbatim
`skip: not now`. The following were verified only by offline tests and are not
confirmed live: the daemon running once per task store in the container, tick
and watchdog runs in `docker logs factory`, the absence of `TELEGRAM_BOT_TOKEN`
from the `t3 serve` environment (`/proc/<pid>/environ` count), one Telegram
message for a task at a gate and none on the next run, and the recorded t3
`thread list` call against the real server (`make smoke`). Debt
`2026-11-06-gh-telegram-live-smoke-deferred` stays open.

Reason: smallest mechanism for each point (operator priority: simplicity,
maintainability, low coupling); every amendment is named so the earlier entry is
read together with this one. Operator decisions (2026-11-10 discussion,
04-CONTEXT D-01..D-21; live check in plan 04-05).

## L27 — Container secrets come from the root `.env`

`infra/factory/secrets/` is removed. The root `.env` (git-ignored, mode 600) is
the single operator-owned source: `FACTORY_GH_TOKEN`, `FACTORY_CLAUDE_TOKEN`,
`TELEGRAM_BOT_TOKEN`, `CODE_FACTORY_TASKS_DIR`. `compose.yaml` maps the three
tokens with `secrets: <name>: environment: <VAR>`, so they are still mounted as
`/run/secrets/<name>` and `entrypoint.sh` / `start-daemon.sh` scope them exactly
as before (L10, L26 D-14). The Makefile passes `--env-file .env` and `factory.up`
refuses to start without the gh and claude tokens.

Rejected: `env_file:` / `environment:` on the service. Every token would land in
PID 1's environment and be inherited by `t3 serve` and every agent, which breaks
the L26 D-14 scoping.

Effect: mounted secret files are now `root:root 0444` instead of `factory:factory
0600`. Agents already ran as the same uid and could read them (L10 residual), so
the exposure does not widen in practice. Editing `.env` needs a container
recreate (`up -d --force-recreate`); `up -d` alone does not remount.

Live check of L26 (plan 04-05) was run on 2026-11-11 and recorded in
`04-UAT.md`; the "NOT run" paragraph above predates it.

Reason: one file the operator already edits (smoke vars live there) beats a
secrets directory with its own permissions and ignore rules. Operator decision
(2026-11-11).

## L28 — Phase 5 dogfood resolutions

Logs the operator decisions of `.planning/phases/05-dogfood/05-CONTEXT.md` and the
planner choices of the Phase 5 plans. Later Phase 5 plans insert their groups
above `Reason:`.

Pinned runner (D-01..D-03):

- **Image from one commit (D-01).** The image carries code-factory installed from
  `git archive` of one commit: `make factory.build REF=<sha>` writes
  `infra/factory/runner/code-factory.tar`, passes `ARG CODE_FACTORY_REF`, and the
  Dockerfile builds a wheel from the archive and installs it with
  `uv tool install --constraints` against the archived `uv.lock`. The build fails
  on an empty ref (the Makefile defaults `REF` to `HEAD`, 2026-11-17, operator; the
  archive is still of a commit, never the working tree), on an archive whose `runner_sha.txt` is not the ref, and on a
  wheel that does not carry it. The ref is also the image label
  `org.opencontainers.image.revision`. Options considered: bake into the image
  (chosen), a venv on the `factory-data` volume, a second clone at the sha.
  Reversible: a Dockerfile and Makefile change.
- **Update and rollback (D-02).** The sequence lives in the operator guide
  (`docs/guides/factory-container.md`, "Update the pinned runner"). A guarded
  `factory.update` target is deferred. Superseded by L31.
- **Sha in the journal (D-03).** Planner choice: the sha is embedded by
  `export-subst` in `src/code_factory/runner_sha.txt` (`.gitattributes`); rejected:
  `ENV` from the build arg, which a working-tree run could not reproduce. Tick
  writes `runner_sha` on every journal line it commits; operator command lines
  leave it `null`.

Acceptance run (D-09, D-09a, D-10):

- **Stage (D-09).** The default pipeline gains `acceptance_run` after the verifier
  stage and before the publish stage, no gate (the operator confirmed UAT before
  the PR). It consumes `spec` and `implementation`, produces `acceptance_report`
  (`cases: list[str]`, `all_passed: bool`) and has `on_fail: implement`. Role flag
  `acceptance: true` on `StageSpec` selects the `AcceptanceReport` base, whose
  `ok_needs_all_passed` mirrors `goal_met` on the verifier: `ok` without
  `all_passed` is rejected by `code-factory report` and on the agent poll. An
  unreproducible case is a fail, never a skip. The draft PR body shows the report
  under `## Acceptance run (...; evidence, not proof)`. Rejected: a generic
  `pass_field` key (more surface than one stage needs). `ai_review` judges only;
  the verifier no longer runs the checks.
- **Checks carry steps (D-09a).** Planner choice: a prompt rule, not a schema.
  `acceptance_checks` stays `list[str]` written as `<steps> -> expected: <result>`;
  the human discuss gate checks it. Rejected: a structured list-of-object field,
  because `FieldType` has no such type and adding one touches report models,
  loader rules, schema rendering and the artifact YAML. Accepted risk: a check
  that is still not reproducible fails `acceptance_run` and returns to
  `implement`, which cannot fix the spec; `stats` shows a recurring
  `acceptance_failed` and the operator files it.
- **Session placement (D-10).** Evidence (`t3 thread start --help`, t3 0.1.7,
  2026-11-10): flags `--base-dir --title --provider --model --worktree --branch
  --wait --json`; `--worktree` always creates a new worktree from a ref; no flag
  attaches a thread to an existing worktree and none sets permissions. So "the
  same worktree and branch" is not possible with t3 0.1.7. Options: (a) own
  worktree branched from the task branch HEAD, reusing the verifier mechanics;
  (b) register the task worktree as its own T3 project (unverified, can commit to
  the task branch). Operator choice, verbatim: "a". The side-session path is now
  shared by the verifier and the acceptance stage (`runs_in_session`,
  `session_branch`, `checked_session_branch`); the code under test is the same
  because the worktree is branched from the task branch HEAD after `rebase` and
  `verify_cmd`. Amends L08 (a second kind of run-scoped thread besides the
  verifier) and the verifier-session wording of L24. Reversible: one executor
  branch and a stage flag.

Consequence: `make smoke` installs the working-tree build over the pin in a
running container; filed as debt `2026-11-11-smoke-replaces-pinned-runner`.

Stage names and the criterion-4 override (D-08, D-11):

- **Names by who does the work (D-11).** `verify_cmd` is now `run_checks` (the
  runner runs `make verify`), `verify_review` is `ai_review` (a second model,
  read-only), `review` is `human_review` (draft PR plus the human gate), and
  `acceptance_run` (a fresh session runs the spec's checks) keeps its name. The
  verifier prompt file is `ai_review.md`. Options considered: rename all three
  (chosen), name only the new stage, operator-supplied names. Scope: live files
  only (src, tests, docs). `.planning/`, L01..L26, `docs/tech_debt/resolved/` and
  the decision-log wording of older entries are not rewritten. Pinned pipelines
  keep their old stage names and prompts (L21); `tests/test_pinned_pre_rename.py`
  runs a pin captured before the rename through `status` and tick. A
  `factory.yaml` that still keys `stage_caps` or `stage_timeout_minutes` by an old
  name fails `lifecycle check` naming the key; the operator guide says to rename
  the keys after upgrading. Artifact names `verify_log` and `verdict` are
  unchanged; renaming them is deferred.
- **Resulting default pipeline.** `discuss [H] -> plan [H] -> implement -> rebase
  -> run_checks -> ai_review -> acceptance_run -> human_review [H]`. This amends
  the L18 default pipeline (its list used the old names and had no
  `acceptance_run`).
- **Criterion-4 override (D-08).** The MVP override removes `acceptance_run` and
  adds a `command` stage (`import_contracts`, `uv run lint-imports`, after
  `run_checks`, `on_fail: implement`); `discuss` and `plan` keep `gate: human`.
  This amends the L20 sentence "an overridden pipeline (drop the `plan` gate, add
  a stage)", because the operator ruled the plan gate mandatory. Options
  considered: drop `acceptance_run` plus add a command stage (chosen), drop the
  plan gate as written, set the plan gate to `auto`. An override that drops a
  consumed artifact needs its own store `templates/pr_body.md` without the matching
  placeholder (the existing L18 load rule); the protocol pins it only for the
  override task. Proven with fakes in `tests/test_lifecycle_command.py` and
  `tests/test_e2e_pipeline.py`; the live run is in plan 05-06.

Score facts (D-12..D-15):

- **Journal facts, derived views (D-12).** The facts a later `stats` cannot rebuild
  are optional typed fields on the journal line the runner already writes:
  `failure`, `diff`, `runner_sha` (05-01), `models`. Options considered: journal
  facts plus derived views (chosen), a separate `scores.jsonl` (a second copy of
  attempts, cost and outcome that can drift from the journal), recomputing from
  `task.yaml` (loses what a retry overwrites). Old lines without the fields still
  load. Reversible: optional fields.
- **Closed failure enum (D-13).** Ten kinds: the eight named in CONTEXT
  (`checks_failed`, `review_rejected`, `acceptance_failed`, `human_rejected`,
  `stalled`, `conflict`, `setup_failed`, `budget_exceeded`) plus `stage_failed`
  (any other agent stage reporting fail, for example `implement`) and `run_error`
  (a run that ended without a report for a reason other than health: thread gone,
  run failed, no report after the nudge). The enum is closed, so every failing
  event needs a member; the free-text `reason` keeps the detail. `stalled` covers
  both health verdicts (stalled and timed out), the reason text says which.
  Classification is one pure function `lifecycle.failure_kind(event, stage)` over
  the event type and the stage's `kind`, `verifier` and `acceptance` flags, never a
  stage id, so it stays right under any user pipeline. A health failure is marked
  on the event (`RunFailed.is_stalled`) because only the caller knows why the run
  ended.
- **Operator reject line (D-12 reading).** D-12 says tick `_commit` is the single
  writer. Operator transitions are journaled by `Operations._steer`, which is also
  the runner (L03: tick and operator commands), and an operator `reject` at a gate
  is a `human_rejected` fact, so `_steer` writes `failure` with the same function.
  ASSUMPTION: this is what the operator meant; confirm or overrule.
- **Reject feedback stays text (D-14).** The notes stay free text in `brief.md` and
  the feedback file; the journal counts them through `failure: human_rejected` and
  never labels their content.
- **Capture points (D-15).** `diff` is read when the publish stage finishes (the
  change the human reviews; the worktree still exists; a re-publish after a reject
  records a new diff and the last one wins), through the new port method
  `SourceControl.diff_stat(worktree, base_sha)` (`git diff --numstat
  <base>...HEAD`, parsed inside the git client; a binary file counts as one file with
  0 added and 0 removed). Rejected: at merge cleanup, where failed and cancelled
  tasks would have none. `models` are the sorted distinct `TokenUsage.model` of the
  run, read in the same pass as its cost; a provider with no usage reader (the
  Codex verifier) records its configured model, the only fact available.
  `runner_sha` came with 05-01. An unreadable diff or model list is logged and
  recorded as null or empty; the transition is always committed.
- **Interaction with an idea.** `docs/ideas/2026-11-10-drop-cost-tracking.md`:
  dropping cost tracking would also drop `models` (same usage read), so that idea
  must keep the usage read.

Stats (D-16, D-18):

- **Read-only, pure, text and JSON (D-16).** `code-factory stats [--json]` reads
  `journal.jsonl`, `task.yaml` and the pinned pipeline and writes nothing; it takes
  no tick lock, like `status`. Two pure modules: `scoring` derives records per task
  (`RunScore`, `TaskOutcome`), `stats` aggregates them across tasks. A run is the
  span from the journal line that starts it to the line that ends it, found through
  four `lifecycle` predicates (`starts_run`, `ends_run`, `is_final_entry`,
  `enters_pr_gate`), so a hold and resume inside a run is one run and no module
  outside `lifecycle` names a status. The records are frozen pydantic models, so
  `--json` is `model_dump_json`. A task whose files cannot be read is listed under
  unreadable and the rest still aggregate. No LLM judge and no agent writes a score
  (L03). Rejected: a `scores.jsonl` kept beside the journal (D-12 above).
- **Hashes on read (D-18).** Each run score carries the sha256 of the pinned stage
  specs and of its stage's pinned prompt text (null for a stage without a prompt),
  computed when `stats` reads, never stored. Equal pins give equal hashes, so a
  shipped prompt and a `templates/` override are told apart by hash. The shipped
  prompts are samples to be read, not the product: each installation tunes its own
  prompts against its own `stats` (a per-installation loop), nothing leaves the
  installation (no telemetry), and `templates/` stays empty during the measurement
  phase so one set of prompts is what gets measured.
- **Recurring-failure flag (D-16).** `stats` lists a (stage, failure kind) pair seen
  in at least `stats.flag_after` distinct tasks (default 3, a positive integer;
  tasks, not runs, so one task failing the same way twice counts once; kinds on one
  stage never merge). The flag is printed with its task ids and nothing else: no
  debt item, task or alert is created, the operator files by hand (the automation
  stays a deferred idea). Options considered: the same pair in at least N tasks
  (chosen), a failure rate per stage over a window (needs a window and a rate
  threshold, and a stage that runs rarely never trips it). Reversible: one config
  key and one pure function.

Export (D-17):

- **Fixture in the task store, finished tasks only (D-17).** `code-factory export
  <id>` writes `<tasks_dir>/fixtures/<id>/`: `brief.md`, `spec.md` and the latest
  `verdict.json` when present, `artifacts/<name>.json` for every artifact (read
  generically, no artifact name in code) and `fixture.json` (task id, title, kind,
  source, base ref and sha, PR url, task outcome, run scores, prompt hashes by
  stage). It is written last, so a fixture without it is incomplete. The names are
  checked against one pattern before any write, the task id is resolved through the
  store first, and the command writes nowhere else. Running it twice rewrites
  byte-identical files (nothing is appended, nothing carries the wall clock).
  Task scans ignore `fixtures/` because it does not match the `T-<n>-` directory
  pattern. Options considered: the task store (chosen; outside the target repo,
  L13), a committed `tests/fixtures/replay/` in the target repo (puts task content
  in the repo history). The replay runner stays the idea
  `2026-11-10-replay-benchmark-model-comparison`.
- **What "finished" means (planner choice).** The gate is `lifecycle.is_finished`:
  `done` and `cancelled`. A `failed` task is refused naming its position, because
  `retry` reopens it and its outcome is not final; export it after the operator
  cancels it, or after the retry ends. The 05-05 plan text said both that a failed
  task exports and that only finished tasks export; the finished-only reading was
  taken as the stricter one. Reversible: widen the check to `failed`.

Dogfood protocol (D-04..D-07, D-18):

- **Labels set by agents, strict test, lenient feeder (D-04).** `Severity:` and
  `Effort: low | high` are set by the filing agent from the rubric in
  `docs/tech_debt/TEMPLATE.md`, never by a human. `tests/test_tech_debt_labels.py`
  runs in `make verify` and fails on a missing or invalid label (the match is
  exact); the feeder's parser stays lenient (Phase 4 D-20). The existing active
  items were backfilled in one agent pass.
- **The feeder runs the dogfood (D-05).** `debt_feeder: {enabled: true, prefer:
  effort}` queues low-effort items first and exercises the Phase 4 feeder in a real
  run. Options considered: feeder plus Effort tags (chosen), the operator
  hand-queues, the default severity order. Reversible: one config key.
- **Gates (D-06).** The shipped default pipeline runs unchanged: discuss and plan
  are human gates, and the draft PR is the final check, so the scores describe the
  pipeline users get. The operator merges by hand (L12).
- **Stop rule (D-07).** Stop when 5 tasks are `done`, `failed` or `cancelled` and at
  least one reached `human_review` with only gate approvals and answers; hard cap
  10 tasks. Options considered: 5 finished with one clean (chosen), 5 merged, a
  fixed time window. The protocol is `docs/guides/dogfood.md`.
- **Measurement boundary (D-18).** The shipped prompts and the default pipeline are
  samples; users own their overrides. The improvement loop is per installation
  (local `stats`, journal facts, export) and nothing is sent anywhere (no
  telemetry). `<tasks_dir>/templates/` stays empty during the run so the measured
  surface equals the repo. A change to a shipped default stays a hypothesis until it
  has run on another target, which needs the L09 `.planning/ROADMAP.md` question
  answered.

First live run (2026-11-11, trial T-0001):

- **`discuss` tests its own checks.** The first spec had two acceptance checks no
  correct diff could satisfy together (a regex that dropped the `+- ...` line the
  other check required), so `acceptance_run` returned `needs_human` after a full run.
  Escalating there is right: the tester must not rewrite an approved spec, and `fail`
  would send an unfixable defect to the implementer until the attempt cap. The fix is
  upstream: the `discuss` prompt now makes the author run each check on a sample of
  the correct output and compare the checks with each other. Options considered:
  prompt change (chosen), letting `ai_review` auto-accept a flagged contradiction
  (weakens the independent tester; wait for `stats` to show how often `needs_human`
  happens), leave it. Reversible: prompt text only.

PR description (2026-11-11, operator decision after reading PR #1):

- **Problem.** The PR body was a 9 KB YAML dump: 55 lines of pytest dots, YAML
  escaping, container paths, and every check in full. Nobody reads that.
- **Decision.** The visible part is at most five short lines: a one-sentence
  summary, `Closes debt: <path>` for a feeder task, `Checks passed`, up to two
  "Before you merge" notes, and a collapsed `Details` with every artifact as
  Markdown. Cost, run count, test and criteria counts and diff size are not in the
  PR (`stats` has them). Red never shows: a task reaches `human_review` only after
  every `on_fail` stage passed.
- **L18 kept.** The renderer names no artifact. A field says its role in the
  pipeline yaml (`pr: summary | note | hidden`); the gates line comes from the
  stages that have `on_fail`; a `command` artifact is shown by its stage kind. The
  shipped `pr_body.md` has no artifact placeholder, so the criterion-4 override no
  longer needs its own template. Old placeholders (`$spec`, `$cost`, ...) still
  work in a user template, now filled with Markdown.
- **Notes are plain words.** `review_notes` (implementation, acceptance_report) and
  the verifier's `issues` are written for a reviewer who has not seen the task: what
  happened and what it means for merging, no commands or regexes. Limits in code:
  summary 160 characters, 2 notes of 120. The wording is prompt-only and unproven
  until live runs.
- **Options considered.** Markdown rendering only (about 4 KB); this layout (about
  0.3 KB visible); prompt changes only (unreliable). `reviewer_summary` is optional
  so older specs and tests still load. Reversible: template and prompts.

Gates from the T3 thread (2026-11-11, operator decision after the first live runs):

- **Problem.** An operator had to run `code-factory approve` in a shell. The person
  is already in T3 talking to the agent, and a typed "LGTM" cannot be trusted: an
  agent cannot prove who wrote it, and keywords are brittle.
- **Decision.** The agent asks with T3's own choice buttons (Claude's
  `AskUserQuestion`, shown by T3 as a `user_input_request`) with exactly the
  options `Approve` and `Reject`, waits for the click, then runs
  `code-factory gate <id> approve` or `gate <id> reject --notes ...`. The runner
  stays the only writer: `gate` reads the thread transcript and refuses unless a
  button question was answered after the stage finished and the answer matches the
  requested decision. Measured live on 2026-11-11: the transcript item records
  `questionAnswer.answers` and `completedAt` (about 3.5 s after the question).
- **Where the check reads.** `GET /api/orchestration/threads/<id>/transcript` on the
  local T3 server, with a bearer token minted per check by `t3 auth session issue
  --scope orchestration:read --ttl 2m` and the header `x-t3-orchestration-protocol:
  2`. Pinned to `t3 0.1.7`; the T3 client owns the route, header and shapes and has a
  contract test, so an upgrade fails loudly.
- **What it does not prove.** The item has no "answered by" field. A click and an API
  answer look alike, and an agent with a shell in the container could mint its own
  token and answer its own question. The check is safe against misreading and mistakes,
  not against an agent that cheats on purpose. The journal reason says `thread`.
- **Scope.** Agent stages with `gate: human` (discuss, plan). `human_review` stays on
  GitHub (merge, request changes, close). The CLI `approve`, `reject` and `answer`
  stay for operators who prefer them. Blocked-question answers through buttons and the
  thread link in the Telegram alert are follow-ups.
- **Options considered.** Keywords in a thread message (brittle, rejected); the agent
  running `approve` after any user message (proves only that a human spoke, rejected);
  a permission `ask` rule (T3 threads run `full-access`, tested live: ignored);
  Telegram buttons (needs a bot listener, kept as an idea). Dogfood protocol: a gate
  click in the thread counts as an operator input like `approve`.
- **Amended 2026-11-12 (operator): buttons right after the report.** The operator
  had to type to the agent before the buttons showed. Now the agent, right after
  `code-factory report` succeeds, writes a short note (shape from the `gate.md`
  template, L14) and asks with the buttons at once. A click counts if it came after
  the latest start of this stage's run (journal `queued -> running`), not after the
  gate entry: the agent asks before tick has moved the task to the gate, so a fast
  click would otherwise be refused. Approve: the agent does nothing more; each tick
  reads the clicks of tasks waiting at an agent gate and applies `Approve`
  (journal reason `thread approve`), at most one tick (2 min) after the click. Reject:
  the agent asks what to change and runs `gate <id> reject --notes ...` as before.
  `gate <id> approve` stays for an agent that runs it anyway. Options considered:
  `gate` applying the pending report itself (two writers of the same transition,
  rejected); the runner sending the buttons once the task is at the gate (a send
  starts a paid agent turn, rejected). A T3 outage at the check is logged and the
  next tick tries again.

First live run, findings (2026-11-11):

- **Sessions survive recreation.** Claude session transcripts lived in the container's
  writable layer, so each `make factory.up` made every open task thread fail with "No
  conversation found with session ID". `/home/factory/.claude/projects` is now the
  `claude-projects` volume (the rest of `~/.claude`, with the GSD install, stays in the
  image). A one-time copy is in the container guide.
- **A report outranks the thread's run id.** Human messages in a task thread start
  new T3 runs, so the thread's latest run no longer matched the stage's run and the
  poll waited forever for a stage that had already reported. A valid `ok`, `fail` or
  `needs_human` report now finishes the stage once the thread is idle or waiting for a
  click; a busy thread still waits, and no report still waits or nudges.

Reason: L06, the runner must not run from the tree it modifies. Operator
decisions (2026-11-10 discussion, 05-CONTEXT D-01..D-19).

## L29 — Task threads carry live status through T3's MCP endpoint (superseded, see decision_log_v1.md)

## L30 — A static HTML dashboard, rendered by tick, served on host localhost (superseded, see decision_log_v1.md)

## L31 — The host updates the pinned runner by itself when the conveyor is quiet

Merged runner fixes stayed off for hours because the image is rebuilt only by
hand (L28 D-02 deferred a guarded `factory.update`). That trigger has fired: the
runner ran `703ad33` while L29 and the gate fix sat merged on `main`.

- **Where.** A host script `infra/factory/update.sh` behind `make factory.update`,
  run by a host timer every 5 minutes (systemd user timer or cron; the guide shows
  both, the operator installs it once). The container has no docker, so the update
  cannot run from inside it.
- **When.** Fetch `origin/main`. Update only if the image label
  `org.opencontainers.image.revision` differs from it and the diff touches the runner
  (`src/`, `pyproject.toml`, `uv.lock`). If the diff touches `infra/factory/` or
  `Makefile`, do not update: compose and the Makefile come from the host checkout,
  which the script never changes. The watchdog alert below then tells the operator.
- **Quiet.** `code-factory stop` first, so tick dispatches nothing new. Wait until
  `status --json` shows no task `running`, at most 60 minutes; on timeout,
  `code-factory start` and try again on the next timer run. The restart then
  kills no agent turn and no command stage.
- **Swap.** Tag the current image `:previous`, `make factory.build REF=<origin/main sha>`,
  then `make factory.up`, then `code-factory start`. Healthy = a tick
  whose journal `runner_sha` or `last_tick_at` shows the new image within 10 minutes.
  Unhealthy or a failed build: retag `:previous`, `factory.up`, `code-factory start`,
  exit non-zero. Nothing touches the host working tree or the task store.
- **Alert.** A watchdog check `runner_stale` (in the container) sends one Telegram
  alert when `origin/main` has runner changes the running sha lacks for more than
  2 hours. It covers a failed, rolled-back or skipped update. The host script sends
  no Telegram itself (L27: the token stays in the container).
- **One at a time.** A `flock` on a file in the repo's `.git` dir; a second run exits.

Amends L28 D-02. Not chosen: an alert only, with a manual rebuild (fixes still land
late); a runner that reinstalls itself from git inside the container (breaks the
one-commit image of L28 D-01).

Reason: the conveyor improves its own runner; a fix that waits for a manual rebuild
does not exist for the tasks running meanwhile. Operator decision (2026-11-13).

Amended 2026-11-13: interval 30 -> 5 min, operator decision (a check is only a
git fetch and an image inspect, so the conveyor picks up fixes with no long gap).
A run that waits for quiet overlaps later timer runs; they hit the lock and exit
with `skip: another update is running`.

Amended 2026-11-13 (T-0031, operator decision at the discuss gate): a sha that rolled
back is written to `factory-update.failed` next to the lock; later runs log
`skip: <sha> failed before` before draining, until `origin/main` moves. A healthy
update removes the file. Replaces T-0019's non-goal "no backoff for a sha that
already failed".

Implementation notes (T-0019, planner choices):

- **Health signal.** `status --json` carries top-level `runner_sha` (the installed
  pin) and `last_tick_at`. Healthy = the new sha and a `last_tick_at` that differs
  from the one read right after `factory.up`. The host parses it with `grep`/`sed`,
  no `jq` or Python on the host.
- **Decide before drain.** Every skip happens before `code-factory drain` (L33), so
  a skipped run never touches the conveyor. If `drain` says `already draining`, the
  operator holds the conveyor: the run skips and never calls `undrain`. An EXIT
  trap undrains a conveyor the script itself drained, so a crash between drain and
  undrain does not leave it held.
- **Watchdog probe.** A narrow `RunnerHistory` port, implemented by `GitClient`,
  fetches the base into the private ref `refs/code-factory/runner-stale` (no ref
  lock fight with tick's fetch of `origin/<base_ref>`) and lists
  `git log --first-parent` commits over `src/`, `pyproject.toml` and `uv.lock`
  since the running sha. Age is measured from the committer time of the oldest
  such commit, which is when it landed on main. The probe is skipped when the
  running sha is not a commit in `target.checkout` (that target is not the
  runner's repo) or the runner runs from a working tree. Episode key:
  `runner_stale:<running sha>:<oldest missing sha>`; config
  `watchdog.checks.runner_stale` (`threshold_minutes: 120`, `action: alert`).

## L32 — A debt item can be closed as won't fix

A tech-debt item that is not worth fixing, or that was merged into another item,
leaves `active/` as `Status: wontfix` with a `Closed: <date>, <reason>` line, moves
to `docs/tech_debt/resolved/` with `git mv` (it once also moved an INDEX row; L35
dropped the INDEX). A merged item names the item it went into. Nothing is deleted.
`make verify` checks that every item under `resolved/` has `Status: resolved` or
`Status: wontfix`, and that a wontfix item has a `Closed:` line.

- **Not chosen.** Deleting the file (loses the history and the reason); a third
  `wontfix/` directory (one more place to look, and the debt feeder already reads
  only `active/`); leaving low-value items active (the debt feeder hands them to
  paid agent runs).
- **When.** Latent-only items whose trigger is far off, items with no effect in the
  factory container, and duplicates. A blocker is never closed this way.

Reason: the backlog is the debt feeder's input, so stale and duplicate items cost
agent runs. Operator decision (2026-11-12).

## L33 — `drain` takes no new work and lets started tasks finish (superseded, see decision_log_v1.md)

## L34 — A human-gate report carries its gate note, and the report command checks it (superseded, see decision_log_v1.md)

## L35 — The ideas and tech-debt directories are their own index

`docs/tech_debt/INDEX.md` and `docs/ideas/INDEX.md` are gone. Every debt PR
appended a row to the end of Active or the top of Resolved, so parallel PRs
edited the same lines and always conflicted. Nothing in the code read the index:
the debt feeder globs `docs/tech_debt/active/**/*.md` and the label checks read
each item file.

- **Index.** `active/` vs `resolved/` is the state; each file's `Severity:`,
  `Effort:` and `Status:` lines are the labels. `make debt.list` and
  `make ideas.list` print the list. A static `README.md` per directory holds the
  rubric and is not edited per item.
- **Filing and resolving.** Add or `git mv` the item file only. Amends the INDEX
  row steps in AGENTS.md and L32.

Not chosen: a generated INDEX checked by `make verify` (still conflicts, only the
fix is mechanical); `merge=union` in `.gitattributes` (can duplicate or misplace a
moved row; unverified whether GitHub's merge honors it).

Reason: parallel debt PRs must not conflict on bookkeeping. Operator decision
(2026-11-13).

## L36 — The dashboard refreshes in place and remembers the operator's view (superseded, see decision_log_v1.md)

## L37 — The debt feeder stops while more than five tasks wait at the first gate (superseded, see decision_log_v1.md)

## L38 — A gate answer that arrives as a message is checked against the click (superseded, see decision_log_v1.md)

## L39 — Publish keeps base-owned paths at the base version

Answers the L09 / L24 D-16 question: parallel tasks do collide on
`.planning/STATE.md`. Every `/gsd-quick` run rewrites the same frontmatter lines
(`last_updated`, `state_head`), the `Last activity:` line and the end of the Quick
Tasks table, so after one task PR merges every other open one conflicts.

- **What.** `target.base_owned_paths` (config, default empty) lists repo-relative
  paths a task branch must not change. The publish stage, after it commits
  leftovers and before it pushes, restores each path to the task's `base_sha` (the
  sha the rebase stage rebased onto) and commits that as
  `chore(cf): keep base-owned paths at base`. A path the base lacks is removed. The
  PR's net diff then leaves the path alone, so a merge-commit or squash merge of
  any number of such PRs does not conflict on it. GitHub's "rebase and merge"
  replays commits and still can.
- **This target.** code-factory's config sets `base_owned_paths: [.planning/STATE.md]`.
  The task's own record stays on the branch in `.planning/quick/<id>/`.
- **Stale log accepted.** On `main`, `STATE.md` no longer gains Quick Tasks rows or
  `Last activity` from tasks. `.planning/quick/` is the source of truth; phase
  position and progress are unaffected (phase work is serial). Not chosen: the
  runner refreshing `STATE.md` on `main` after a merge (an unreviewed push to main),
  an operator `make state.sync` target.
- **Guard.** A configured path with no `base_sha` refuses the stage
  (`StageSetupError`) instead of guessing a base.
- **Rollback.** Empty the config list; a restore commit is an ordinary commit on the
  task branch and reverts cleanly.

Not chosen: untracking `STATE.md` (fresh worktrees lose gsd's position); a
`merge=union` attribute (GitHub ignores merge drivers, and union duplicates YAML
keys); runner re-rebase of open PRs after each merge (serial merges, more code). The
path list is config, not code, so the runner keeps no gsd file names (L09).

Reason: several task PRs must merge one after another with no hand-resolved
conflicts. Operator decision (2026-11-14).

## L40 — The dashboard hides finished tasks by default and keeps the view in the URL (superseded, see decision_log_v1.md)

## L41 — A supervisor restarts a dead daemon and the watchdog reports each restart (superseded, see decision_log_v1.md)

## L42 — ruff format skips markdown

`ruff format` (0.17) also formats ```` ```python ```` fences in `*.md`. Agents
write markdown mid-phase (`.planning/` PATTERNS/SUMMARY, `docs/`, `.code-factory/`
specs and plans), so an unformatted excerpt failed `make verify` and the pre-commit
hook blocked commits that touched no code.

- **What.** `[tool.ruff.format] exclude = ["*.md"]` in `pyproject.toml`. Format
  only: `ruff check` already skips markdown. `*.py` is formatted and checked as before.
- **Explicit paths still format.** No `force-exclude`, so `uv run ruff format x.md`
  still rewrites a file on request; `make verify`/`make fmt` pass `.` and the
  pre-commit `ruff-format` hook takes only Python files.
- **Rollback.** Delete the table.

Not chosen: excluding only `.planning` (leaves `docs/` and `.code-factory/` with the
same blocker); keeping fence formatting and making executors run `ruff format` on
markdown (rewrites quoted excerpts, one more step agents forget).

Reason: prose excerpts are not code; a style gate on them blocked unrelated commits.
Operator decision (2026-11-14).

## L43 — An invalid factory.yaml alerts the saved destination (superseded, see decision_log_v1.md)

## L44 — A usage limit hit pauses dispatch

A Claude run that hit its provider usage limit failed like any other: it burned
attempts and the task ended `failed` although nothing was wrong with it. Amends L24
D-14 (usage-limit pause deferred) and L26 D-06 (global-pause alert dropped).

- **Detection.** A typed transcript record: `type` assistant, the API-error flag true,
  `error` equal to `rate_limit`. Only `clients/claude_usage.py` reads it
  (`limit_hits_for`); no reply text is parsed. ASSUMPTION: a provider usage limit
  (subscription 5-hour or weekly) surfaces as `rate_limit`. A real hit has never been
  seen, so this is unverified until the first one. If a real hit shows another value,
  add it in the client only. Only AGENT stages are checked; a provider with no reader
  sees no hits.
- **Pause.** `usage_limit.pause_minutes` is 1-1440, default 60. The transcript has no
  typed reset time, so `until = hit.at + pause_minutes`. A later hit extends the pause
  and it never shrinks. The pause lives in `usage_pause.json`, written atomically by
  tick only, before the task commit, so a crash replays to the same `until`. An
  unreadable file logs an error and counts as active for `pause_minutes` from its
  mtime (stability over speed).
- **Requeue.** The `UsageLimited` event moves a live run from running to queued at the
  same stage. It consumes no attempt (`stage_attempts` and `last_error` are
  unchanged), adds the run cost, sets `not_before` to `until` and uses the journal
  reason `usage limit`. A run whose `report.json` already exists is polled and applied
  as finished instead. The limit check comes before the per-task budget check, and the
  limited session is never polled or nudged.
- **Dispatch.** Decision reason `usage_limit`, checked before `draining`, `daily_budget`,
  `task_budget` and `backoff`, in `tick` and `tick --dry-run`. Reconcile, gates and the
  debt feed continue.
- **Operator.** `code-factory unpause` removes the pause file; it is idempotent, needs
  no config and no tick lock. `status` prints `usage pause until <ISO>` and
  `status --json` carries `usage_pause_until` while a pause is active.
- **Alert.** The watchdog check `usage_limit_pause` (default alert) finds an active
  pause and is keyed by `until`, so an extended pause alerts once more. It uses the L26
  D-05 Finding format with the subject `watchdog: usage_limit_pause`, chosen over a
  custom subject so it reuses the formatter.
- **Accepted.** A short 429 burst that Claude Code gives up on also reads as
  `rate_limit` and pauses for `pause_minutes`. `unpause` lifts it early.
- **Rollback.** `unpause` removes the only new state. Reverting the change leaves a
  stale `usage_pause.json` that nothing reads; a requeued task is an ordinary
  `queued` task.

Not chosen: matching the limit message text; a reset time parsed from text; per-provider
or per-model pauses.

Reason: while a limit holds, every dispatched run fails for no fault of the task, and a
typed field avoids guessing at text nobody has seen. Human decision at the T-0045 spec
gate (2026-11-16).

## L45 — A daemon job runs under a guard that kills everything it started (superseded, see decision_log_v1.md)

## L46 — One container per project, from the same repo

An operator who works on several projects runs one factory container per project,
each with its own secrets, volumes, network, host ports and container name.

- **What.** `infra/factory/instance.override.yml` is layered over `compose.yaml`
  with `-p <name>` and the instance's own `.env` (`instances/<name>/`, git-ignored;
  template in `instances/example/`). Container `factory-<name>`; host ports,
  project name and the project's credentials file (`project.env`, mounted read-only
  at `/run/project.env`) all come from that `.env`. The override also sets the
  top-level `name`, so a forgotten `-p` cannot land on another instance's volumes.
  With no instance files, `compose.yaml` renders exactly as before.
- **Commands.** The `factory.*` Makefile targets take `INSTANCE=<name>`, read from the
  command line only (an exported `INSTANCE` is ignored, so it cannot redirect the
  default container). `--env-file` is an absolute
  path, and the four token and store variables are unset (`env -u`) for the call. A guard refuses an empty
  or malformed name, a missing `instances/<name>/.env`, or an `INSTANCE_NAME` that
  differs from the folder.
- **Why no runner change.** A daemon serves exactly one store
  (`CODE_FACTORY_TASKS_DIR`), its locks live in that store, and the dashboard port
  is the container's own 7332; separate volumes make every instance independent.
- **Secrets.** Verified (compose v2.24.7 and v5.7.1, `up` against a fake Engine
  API, empty shell environment): `secrets: environment:` takes its value from
  `--env-file`, so the three secrets stay as in L27. An exported shell variable of
  the same name wins over `.env`; the instance README says to unset them.
- **Not chosen.** Per-project unix users or file permissions inside one container
  (agents share a uid, L10 residual); `file:` secret sources (not needed).
- **Residuals.** The host runs one instance: `DEFAULT_INSTANCE` in the `Makefile`
  (`radar`) is what every `factory.*` target, `make factory.update` included, drives
  without `INSTANCE=`; the old no-instance default container `factory` is no longer
  reachable through `make`. `update.sh <instance>` takes its pin from the image the
  container `factory-<instance>` runs, not from the `:dev` tag (L31). Operator
  decision (2026-11-19).
  Instances share the image `code-factory/factory:dev` and
  the read-only `customizations/` mount (L14).
- **Rollback.** Delete the override and `instances/`; the default setup is untouched.

Reason: operator decision (2026-11-17); isolation by container boundary is the
smallest mechanism that keeps one project's secrets away from another.

## L47 — YOLO mode: a project without human gates, runner merges (supersedes L12 for YOLO projects) (superseded, see decision_log_v1.md)

## L48 — A task declares its e2e test or waives it, and the runner runs the suite

Agent-reported acceptance (`acceptance_run`, D-09) is evidence, not proof, and
leaves nothing a later run can repeat. Every task now either ships an e2e test
the runner executes, or says in the spec why it has none.

- **Spec fields.** `spec` gains `e2e_tests: list[path]` (optional, default empty)
  and `e2e_waiver: str` (optional). An ok discuss report needs exactly one of:
  non-empty tests, non-blank waiver (checked by `code-factory report`). The human discuss and plan gates read both. UI tasks list Playwright specs
  (`e2e/retry.spec.ts`); programmatic tasks list live tests that start the real
  process against a real git repo, filesystem or database in a throwaway sandbox.
  A waiver is a reason, e.g. "rename, no behavior change, `make verify` covers it".
- **Stage.** New `run_e2e` command stage between `run_checks` and `ai_review`,
  `on_fail: implement`, producing `e2e_log`. A pure function checks first that
  every declared test file is added or changed against the base ref (deleted files
  do not count); a missing or untouched file fails the stage before anything runs.
  Then the runner runs `target.e2e_command` (new key, default none) for the whole
  e2e suite, so regressions in older tests fail the task too. A waived task skips
  the stage and logs the waiver.
- **No command configured.** A task that declares tests while `target.e2e_command`
  is unset cannot start the stage: like any setup error it stays queued on the
  stage with that reason as `last_error`, backs off, counts one failure per try,
  and `max_attempts_per_stage` ends it as `failed`. It never passes silently.
- **Failures.** A failing run counts one failure on the stage (L22) and returns to
  `implement` with the log as feedback; `max_attempts_per_stage` ends it as
  `failed`. No automatic re-run of a failed e2e: a re-run hides flakiness.
- **Evidence.** The `e2e_log` line appears in the draft PR body like `verify_log`.
  Playwright traces and screenshots under `target.e2e_artifacts_dir` are copied
  into the task run's `e2e_artifacts/` folder; there is no separate `## E2E` PR
  section.
- **Live means own sandbox.** Real own process, real DB and filesystem, real local
  git. Third-party, paid or production endpoints are out: use a local stub
  (`tests/http_stub.py` style) in the task's tests; real-service checks stay
  opt-in smoke (`make smoke`).
- **Waiver check.** `ai_review` judges the waiver reason; an unconvincing one is
  `goal_met: false` with the issue named. Under `yolo: true` (L47) this is the
  only check on a waiver.
- **Not changed.** `acceptance_run` stays in the default pipeline as the check for
  waived tasks; remove it once `stats` shows it adds nothing for e2e tasks. I03
  (e2e as target-repo CI after an integration PR) is not promoted; this decision
  is the per-task runner-side gate and does not need an integration branch.
- **Not chosen.** A blanket e2e requirement for every task (refactor, docs and
  debt tasks have no behavior to drive, so it breeds empty tests). A spec-supplied
  shell command run by the runner (under YOLO nobody reviews it before it
  executes with the runner's permissions). Agent-written e2e left to target CI
  only (I03: needs integration infrastructure first).
- **Residuals.** The "no real third-party" rule is prompt text plus review, not a
  network sandbox: UNVERIFIED whether the `factory` container blocks egress. Two
  parallel tasks collide on ports; the runner must hand each task a free port
  (`CF_E2E_PORT`), design at implementation. The runner probes the free port by
  binding and closing a socket, so a suite can lose the port to another process
  between probe and bind. A failure to read the declaration, or a missing suite on a
  crash re-attach, ends the run as a stage failure (`RunFailed`) instead of the
  cannot-start path of `prepare`. Playwright browsers must exist in the
  `factory` image, a separate infra change. A declared test that asserts nothing
  passes the file check; only `ai_review` can catch it. Conditional stage skip
  (waiver) needs loader support that does not exist yet: ASSUMPTION, verify before
  implementing.
- **Rollback.** Drop `run_e2e` from the pipeline and the two spec fields;
  `target.e2e_command` becomes unused. Pinned pipelines (L21) are unaffected.

Reason: operator decision (2026-11-18); a repeatable test the runner executes is
evidence the agent cannot fake, and a waiver keeps the rule from forcing empty
tests onto tasks with no behavior to test.


## L49 — Manager agent for YOLO mode (amends L47 and L04) (superseded, see decision_log_v1.md)

## L50 — `init` seeds Claude agents and prices (superseded, see decision_log_v1.md)

## L51 — The pipeline runs as a T3 workflow (cf@2), next to the Python runner until cutover

cf drove T3 threads from its own daemon, tick, lifecycle reducer and file task store. T3 0.1.12
ships a durable workflow engine that does that part: a journal with replay after restart, agent
steps in worktrees, human questions, PR waits, triggers, a shared store.

- **What.** The pipeline is one TypeScript workflow, `t3/workflows/cf.ts` (`cf@2`, plus
  `cf-watch` and `cf-debt`), installed into `~/.t3/workflows` by `make t3.deploy`. Policy is kept:
  spec/plan gates with the 0.2 ambiguity auto-gate, verify and e2e run by the pipeline (L48),
  reviewer model differs from the implementer, rebase-conflict handoff, draft PR, human merge,
  usage-limit pause (L44), WIP review cap. Tasks start with `t3/bin/cf add`. Design, mapping and
  what was checked live: `docs/design/t3-workflows.md`.
- **Pin.** `T3_VERSION=0.1.12` in the image. Workflows are a T3 Labs feature
  (`workflowsEnabled`); T3 DB migrations are one-way, so the pin only moves forward.
- **Amends.** L07 (deterministic tick) and L08 (one task = one T3 thread, tick sends stages): for
  cf@2 the T3 engine replaces tick, and a task is one workflow run whose stages share one
  implementer thread, with separate reviewer/acceptance threads. The Python runner and its
  decisions stay valid until cutover; both can run at once.
- **Not chosen.** Keeping all orchestration in Python (duplicates the engine); Python policy over
  a T3 executor (two state stores for one pipeline).
- **Not ported yet.** (USD budgets: ported as cf@3 `budgetUsd`, L55.) Manager agent (L49), YOLO merge (L47), base-owned paths
  (L39), GSD pin, watchdog disk/token checks.
- **Alerts (amends L26 D-14, 2026-11-26).** `cf-watch` sends Telegram itself: `config/alerts.json`
  names the token file (`/run/secrets/telegram_token`) and the chat. The token is read at send time
  inside the `watch` step and is never journaled or logged, but it now passes through `t3 serve`'s
  memory, not only the daemon's environment. The residual L26 already names is unchanged: agents
  run as the same uid and could always read that file. Rollback: set `telegramTokenFile` to null
  (alerts go to the store only).
- **Alerts, T-0106 (2026-11-26).** `cf-watch` runs every 5 min and alerts at once, at any hour, on a
  new question (one identity per PR commit: `human-K` re-asks are not new), a stopped or paused run,
  the usage pause turning on or off, a workflow file that failed to load, `/factory` below 1 GB and
  an image more than 2 h behind `origin/main` on `t3`, `infra` or `Makefile`. An open question is
  reminded every `reminderEvery` only inside `workHours` in `timezone` (default 09:00-21:00
  Asia/Singapore), with one digest on the first pass of the day. Only an accepted Telegram send is
  recorded, so a refused one is retried. `questionStaleHours` is dropped. This closes the v1
  disk and image-stale checks "not ported yet" above (the token, tick and daemon checks are moot).
  The step reads `~/.t3/userdata/logs/server.trace.ndjson` (T3 has no load-error API) and the
  image's `t3/REVISION`; no new secret or privilege. Rollback: revert the commit and redeploy.
- **Rollback.** Remove `~/.t3/workflows/cf.ts`; keep the Python runner. Do not roll the T3 pin
  back against a migrated DB.
- **Amended by L52.** The Python runner is removed; "until cutover" is over.

Reason: drop ~6k LOC of orchestration that T3 now provides, keep cf's policy in one file.
Operator decision (2026-11-26).

## L52 — v1 Python runner removed

The v1 runner was drained (`/factory/tasks/radar` holds `DRAIN` and no task) and cf@2 (L51) has
merged real PRs. The operator chose to drop v1 now rather than port its remaining features
first.

- **What.** `src/code_factory/` and its tests are deleted. The image installs no Python package:
  `make factory.build` archives `Makefile` and `t3/` at one commit, the entrypoint runs
  `make t3.deploy` from that copy at every start (`~/.t3` is a volume) and then `exec t3 serve`.
  `~/.t3/workflows/bin` is on PATH. `factory-daemon`, `factory-dashboard`, port 7332,
  `CODE_FACTORY_TASKS_DIR` and the `customizations/` mount are gone. `make verify` is ruff
  (`t3/bin`, `tests`), mypy (`tests`), the fake-done marker scan over `t3` and `infra`, the
  INDEX check, pytest over the infra and debt-label tests, and `t3.test`.
- **Pin kept (L28 D-01).** The image is still one commit, labelled
  `org.opencontainers.image.revision`, and the Dockerfile checks the archive against
  `CODE_FACTORY_REF` through the export-subst file `t3/REVISION`. Not chosen: copying `t3/` from
  the build context, which would bake the host working tree and break the L31 pin.
- **Update (amends L31).** `update.sh` triggers on a diff under `t3/` (still skipping
  `infra/factory/` and `Makefile` diffs), builds first, then waits until no `cf` run is
  `running` or `waiting` on an agent turn, then `factory.up`. Healthy = the container runs the
  new revision and `t3 workflow list` and `cf status` answer within 10 minutes. The drain is
  `cf pause` (reason `factory-update`) set before the quiet wait and removed after the health
  check or on any exit, only when it is still the script's own; another live pause is never
  touched. cf@2 runs replay after a restart. Rollback to `:previous` and the failed-sha marker
  are kept. ASSUMPTION (unverified): T3 shows an agent wait as `waiting` with detail
  `agent <step>`, and a turn cut by a restart is not safe to rely on. Residual gap: a run
  between its `pause?` step and its agent start when the pause is set.
- **Update skips narrowed (amends the Update bullet, 2026-11-27).** A `Makefile` diff no longer
  blocks the update by itself. `update.sh` skips when the diff touches `infra/factory/`, or when
  the `Makefile` diff changes anything beyond the `t3.*` targets (their header and `##` help,
  recipe lines and `.PHONY` names); `infra/factory/makefile_scope.awk` classifies
  `git diff -U0 <pin> <new> -- Makefile` as `t3-only` or `other` and fails closed to `other`. The
  `t3.*` targets run inside the container from the image's own archive, so a new image carries
  them; the `factory.*` targets run on the host from its checkout, so they need a person. The
  skip log line names the rule (`rule infra/factory/` or `rule Makefile`). Operator decision
  (2026-11-27).
- **A restart reloads `cf.ts` from the image.** Live runs survive only if their workflow
  version is still in that file, so the AGENTS.md rule (bump `version`, keep the old body)
  now also guards image updates.
- **Supersedes** the runner parts of L03, L07, L08, L11, L13–L26, L29, L30, L33, L34,
  L36–L38, L40, L41, L43–L45 and L48–L50 (file task store, tick, clients, watchdog, dashboard,
  daemon, manager, `factory.yaml`, runtime deps). Their policy lives on only where cf@2 ports
  it (L51). **Amends** L01 (stack: a TypeScript T3 workflow plus a stdlib Python CLI; Python
  and uv stay for the CLI and the checks), L10 (the container runs only `t3 serve`), L27 (the
  Telegram secret now feeds cf-watch, L51 "Alerts"), L28 and L31 (above), L39 and L47 (not
  ported). L02, L04–L06, L09, L12, L32, L35, L42 and L46 stand.
- **Not ported.** One tech-debt item each in `docs/tech_debt/active/2026-11-26-*.md`: USD spend
  limits (L24), manager agent (L49), YOLO merge (L47), base-owned paths (L39), stats/export,
  watchdog disk/T3-token/image-stale checks, custom stage list, init creating the T3 project.
  The 34 open v1 debt items are closed as won't fix (L32). The dashboard (L30, L36, L40) is
  replaced by `cf ls` and the T3 UI.
- **Rollback.** Revert the PR that made this change and rebuild the image
  (`make factory.build && make factory.up`); the v1 store is untouched on the volume. Do not
  roll the T3 pin back (L51).

Reason: v1 was drained and duplicated what T3 now does; ~56k lines go. Operator decision
(2026-11-26).

## L53 — The factory image ships chromium; the container stays the sandbox

Agents that test or inspect a web UI had no browser: the image had no chromium, and a Playwright
download is lost on every container recreation (`~/.cache` is not on a volume). L48 already said
Playwright browsers must exist in the image.

- **What.** The image installs Debian `chromium`. `CHROME_BIN` and `PUPPETEER_EXECUTABLE_PATH` point
  at `/usr/bin/chromium`; Playwright callers pass `executablePath`. `/etc/chromium.d/factory-container` adds `--no-sandbox`
  to every launch through the Debian wrapper, because `cap_drop: ALL` and `no-new-privileges`
  leave chromium no way to build its own sandbox. `compose.yaml` sets `shm_size: 1gb`; Docker's
  64 MB `/dev/shm` crashes chromium on ordinary pages.
- **Why the container is still the boundary.** Isolation (L10) is kept whole: the hardening set,
  the secret mounts and the loopback-only port do not change. A page an agent opens can run code in
  chromium without chromium's sandbox, so what it can reach is what the `factory` user can reach:
  `/factory`, `~/.t3` and the secrets mounted for `t3 serve`. That is the same reach the agent's
  own shell already has. Not chosen: dropping the container for the host (agents with `sudo` and
  the docker group would hold root on the machine); a host chromium over remote debugging (an
  unauthenticated port with the host's cookies and network); Playwright's own download (lost on
  recreate).
- **Update path.** The diff touches `infra/factory/`, so `update.sh` skips it (L31, L52): the
  operator applies it by hand (`git pull`, `make factory.build`, `make factory.up`).
- **Rollback.** Revert the commit and rebuild; `:previous` holds the image before it.

Reason: operator decision (2026-11-26): agents should have the tools a developer has inside the
container; the machine behind it stays out of reach.

## L54 — YOLO for cf@2/cf@3: merge on green checks, live test after the merge, revert and hold (supersedes L47 for the T3 workflow)

L47 gave the v1 runner a YOLO mode; the runner is gone (L52) and cf@2 always waits for a human
merge. `cf` becomes workflow version 3 and ports YOLO to it.

- **What.** `yolo: true` in `config/repos/<repo>.json` (default `false`, missing = false) and
  `postMerge: { command, timeoutMinutes }` (default `{ null, 30 }`). Both are optional, so every
  existing config keeps working. With `yolo: true`:
  - spec and plan gates act as `auto` (`planGate: "none"` stays none). An auto gate still asks when
    the agent has open questions or ambiguity is above `autoGateMaxAmbiguity`, and cf-watch alerts
    and reminds as for any question: YOLO never guesses an answer.
  - after `publish-pr` the human gate is replaced by: mark the PR ready, settle 2 min (CI must have
    registered its checks, or "none" would mean "not started"), `pullRequests.wait` for checks
    (30 min), then the pure `checksVerdict`: `passing`/`none` → merge; `failing` → a fix round
    (failing check names and links to the implementer thread, full cycle, force-with-lease push, wait
    again; at most `maxReviewRounds` rounds, then the run stops); still `pending` or timed out → the
    existing human PR gate, so a person decides; merged elsewhere → completed; closed → stopped.
  - after the merge, if `postMerge.command` is set: a fresh detached worktree of `origin/<base>`
    runs it (`sh -lc`, `timeoutMinutes`). On failure the run opens a revert PR
    (`pullRequests.act(pr, "revert")`; if that fails, `git revert` of the merge commit on
    `cf/<id>-revert` and `gh pr create`), sets the repo hold and stops, naming the PR, the revert PR
    and the hold. The workflow never merges the revert PR: the operator merges it after its own live
    test.
- **Repo hold.** `cf/hold/<repo>` = `{ since, reason, pr, revertPr, runId }` in the store. Every cf@3
  run (any `yolo` value) waits on it before taking its start slot (re-check every 10 min, or at
  once on `cf unhold`). `cf hold <repo> "<reason>"` and `cf unhold <repo>` set and clear it by
  hand; cf-watch alerts once when it turns on and once when it turns off (`cf/alerts/hold/<repo>`).
  Why: after a failed live test the next task would build on a broken main.
- **Versions.** cf@3 and cf@2 share one body behind a flag (the run context carries only the run
  id, not the version). cf@2 keeps exactly its steps and payload schema; a cf@3 run of a config
  without `yolo` differs from it only by the `hold-check-N` steps. New steps exist only on the
  `yolo: true` path. Remove version 2 from `cf.ts` once `cf ls --all` shows no unfinished v2 run.
- **Live test of code-factory itself.** `t3/bin/live-check.sh` (deploy if the deployed files differ,
  wait for the "Workflows registered" log event, every `name@version` of `t3/workflows/*.ts` is
  registered, no "not loaded" event, a manual cf-watch and cf-debt run end completed or skipped).
  It is idempotent because its own deploy reloads the runtime, which re-runs the step.
- **Not chosen.** Merging on pending checks (L47 did after a settle time: here pending asks a
  person). Merging the revert PR by the workflow (an unverified revert on a broken main is the
  operator's call). A per-task switch (one flag per repo, as L47). Pinning the head commit at
  merge (`act` has no `--match-head-commit`; only the run pushes the task branch). A separate v2
  file (the shared body is the smaller change).
- **Residuals.** A repo with no CI merges on `none` after the 2-minute settle, on the reviewer's
  verdict alone. A PR with required checks the token cannot read looks like `none`. A run in the
  checks wait keeps its run slot (it is not at a human gate). The `act` call `revert` is verified
  only on the first live run (ASSUMPTION: works with the project's credentials). The revert fallback
  handles squash and merge commits; for `rebase` it reverts only the last commit. The debt feeder
  plus YOLO is a closed loop with no human in it, bounded by `maxQueued`, `maxRunning` and the
  provider limits: the operator keeps or removes `debt`.
- **Rollback.** Set `yolo: false` (or remove it): the next run has human gates and a human merge. A
  held repo: `cf unhold <repo>`. Merged work stays merged. Removing cf@3 from `cf.ts` is only safe
  with no unfinished v3 run.

- **Amendment (T-0113): a conflict at merge is a fix round; commands keep the server PATH.** Found
  live: two YOLO tasks edited one line; the first merged, GitHub refused the second
  (`yolo-merge` failed, the run paused, `resumeAfter` retried a merge that cannot succeed). Now the
  merge is `step.try` `yolo-merge-<k>`; after a refusal `yolo-merge-state-<k>` reads
  `mergeable,mergeStateStatus,state` and the pure `mergeOutcome` gives `merged | conflict | other`.
  `conflict` (also `BEHIND`) runs `cycle` (rebase first, conflict handed to the implementer) as cycle
  `20000 + k`, then `yolo-merge-push-<k>`, a settle, a checks wait and the merge again; it shares the
  `maxReviewRounds` counter with failing checks. `other` goes to the human PR gate with the error in
  the ask data; it never pauses. No new version: the old `yolo-merge` step is no longer called and
  the new steps have new names, as T-0110 did for `budget?` (ASSUMPTION: the engine looks journal
  entries up by name and ignores unused ones; if a replay of a run that passed `yolo-merge` fails,
  register cf version 4 and keep v3). Also `verifyCommand`, `e2eCommand` and `postMerge.command`
  run as `sh -lc` with the server's PATH put back in front: a login shell resets PATH and dropped
  `t3` from `live-check.sh`, which reverted T-0110's merge.

Reason: operator decision (2026-11-26): some repos are low-risk enough that review bandwidth is the
only cost of the gates; the live test and the hold bound the damage of a bad merge.

## L55 — Optional USD spend limits for cf@3, cost from the Claude transcripts, off by default (amends L24 for the workflow)

L24 D-13/D-14 priced runs and stopped them over a USD budget; the v1 runner is gone (L52) and cf@2
had only the pause switch. With API-key billing nothing bounded a loop of agent turns.

- **What.** `budgetUsd: { perTask: number | null, perDay: number | null }` in `config/repos/<repo>.json`
  (default and in every config: both `null` = off; a missing, mistyped or non-positive value is off).
  Only cf@3 and only with a limit set: before each agent step a `<n>/budget?` step reads the spend
  and returns `{ taskUsd, dayUsd, verdict, note }`.
  - `stop-task` (task spend >= `perTask`): the run stops, reason = spend and limit (cf-watch alerts
    on stopped runs).
  - `pause-day` (today's spend over all cf tasks >= `perDay`): `cf/pause` is set until the next 00:00
    in the alerts `timezone` (default `Asia/Singapore`; never UTC or the process zone), reason = spend
    and limit, never replacing a later pause; the step then sleeps through the normal `pause?` path
    (cf-watch alerts on pause on/off). The task limit wins when both trip.
  - Both `null`: no `budget?` step exists, no I/O beyond reading the config. cf@2 keeps exactly its
    steps (the step sits behind `isV3`).
- **Cost source.** Claude Code transcripts `~/.claude/projects/<cwd with / and . as ->/<session>.jsonl`
  (and `<session>/subagents/*.jsonl`). cf threads run in T3 worktrees `cf-T-NNNN-<slug>-<hash>`
  (implementer, reviewer and acceptance alike), so a task's spend is every transcript in a dir
  containing `cf-T-NNNN-` (the trailing `-` keeps T-0101 apart from T-01011; ids come from one
  counter, so repos do not collide); the day's spend is every message timestamped today (in `timezone`)
  across all `cf-T-` dirs. Verified on the T-0108 files: `assistant` lines carry `message.model`,
  `message.usage` and a UTC `timestamp`; a message is written once per content block with the same
  `message.id` and identical usage (378 lines = 200 messages), so lines are deduplicated by id.
- **Prices.** USD per 1M tokens, defaults in `lib/policy.ts` (the v1 seed: Sonnet 5.5, Opus 5.5,
  Haiku 5.5), overridden or extended by an optional `config/prices.json`
  (`{ "<model>": { input, output, cacheWrite5m, cacheWrite1h, cacheRead } }`; only `input` and `output`
  are required). Cache writes are priced per tier (5 minutes 1.25x input, 1 hour 2x): every cf
  write is the 1-hour tier, so the v1 single `cache_write` (5-minute rate) would under-count by about
  19%. Priced per tier, T-0108 costs $11.3443, equal to the sum of Claude's own `cost-state.totalCostUSD`
  over its 10 sessions. A model with no price counts at the dearest known price and is named in the
  step's `note`; a line without the cache tier split counts every write as 1 hour.
- **CLI.** `cf spend [T-NNNN ...]` prints today's spend and each task's (default: live tasks) through
  the same code (`lib/spend-cli.ts`).
- **Not chosen.** Claude's `cost-state` record as the source (a per-session snapshot with no message
  time, so no day split; kept as the cross-check); a limit checked inside the agent step (the pause
  step is where all gating already sits); a hard stop for the day limit (pausing resumes by itself at
  midnight; a task limit is the hard stop).
- **Residuals.** Codex and other providers are not priced (their usage is not read). The day figure
  covers only cf worktrees, not other Claude sessions on the machine (v1 counted all of them). The
  limit is checked before an agent step, not during one: a single step can overshoot. The transcript
  layout and the worktree naming are a Claude Code and T3 convention (ASSUMPTION: stable; a change
  reads as zero spend, so the limits fail open, and `cf spend` shows it). Prices go stale when
  Anthropic changes them; the operator edits `config/prices.json`. ASSUMPTION: transcripts under
  `subagents/` hold usage not repeated in the parent file (seen only in a non-cf dir); a repeat is
  harmless because of the dedupe.
- **Rollback.** Set both limits to `null` (or remove `budgetUsd`): the next agent step has no check.
  A day pause set by a limit: `cf unpause`. A stopped task: `cf add` again with higher limits.

Reason: operator request (T-0110) for an opt-in guard against runaway spend on per-token billing,
with no change for anyone who does not set a limit.

## L56 — A container start deploys the image's commit only over no deploy or an older one (amends L52)

L52 had the entrypoint run `make t3.deploy` from the image's commit at every start. `~/.t3` is a
volume, so after a deploy from a newer `main` (post-merge, T-0105 hot reload) a T3 restart replaced
the newer `cf.ts`, `lib/` and prompts with the image's, and a cf version that exists only on newer
`main` was missing at boot.

- **Marker.** `make t3.mark` (run last by `make t3.deploy`, and by `live-check.sh` when it skips a
  deploy because the files already equal the tree) writes `~/.t3/workflows/DEPLOYED`: one line
  `<full sha> <commit unix time>`. Source: `git rev-parse HEAD` and `git log -1 --format=%ct` in a
  checkout; in the image (a `git archive`, no history) the export-subst files `t3/REVISION` and
  `t3/REVISION_TIME`. The marker is rewritten only when it changes. A deploy that fails before the
  marker leaves the old marker, so the next start deploys again.
- **Rule.** The entrypoint deploys when the marker is missing, empty or unparseable, or the image's
  commit time is strictly greater than the deployed one. Equal time (even another sha) and older
  skip. Each start logs one line `factory-entrypoint deploy: <verdict> (image <sha> <time>,
  deployed <sha> <time>)`; verdicts: `deploy-no-marker`, `deploy-bad-marker`, `deploy-older`,
  `deploy-bad-image-time`, `skip-equal`, `skip-newer`.
- **Why commit time, not ancestry.** The image has no git history, so ancestry cannot be asked.
  Limitation: a commit with an older committer time (rebase, revert with a skewed clock) does not
  override a newer deploy; run `make t3.deploy` by hand or delete `DEPLOYED`.
- **Update path.** `update.sh` builds an image of a newer `origin/main`, whose commit time is not
  older than any deploy from main, so the restart redeploys it as before. A `main` checkout deployed
  by hand moves the marker to that checkout's commit, older or not.
- **Rollback.** Delete `~/.t3/workflows/DEPLOYED` to force the next start to deploy the image's
  commit, or revert the commit and rebuild the image to return to L52's deploy at every start.

Reason: tech debt `entrypoint-redeploys-image-commit` (T-0105 follow-up); T-0122.

## L57 — cf@4: the pause is a `cf-pause` wait that `cf unpause` signals (amends L55)

In cf@2 and cf@3, `runAgent` read the pause in a `<n>/pause?` step and then ran
`sleep("<n>/paused", "<minutes> minutes")`. The sleep is sized when the step starts, so
`cf unpause` (which only deletes `cf/pause`) did not wake it: after an operator rebuild unpaused, a
run idled ~45 min with free slots and queued work (T-0134).

- **What.** cf@4 is cf@3 with one change. Before each agent step `runAgent` loops: step
  `<n>/pause-check-K` returns the whole minutes left of the pause (0 = off); while above 0, `wait`
  `<n>/pause-wait-K` on channel `cf-pause`, timeout `min(left, 10)` minutes (`pauseWaitMinutes`), then
  check again with K+1. A log line says whether the wait was woken or timed out. The 10-minute cap
  makes a pause that was extended or shortened noticed with no signal, like `cf-slot` and `cf-hold`.
- **Wake.** `cf unpause` deletes `cf/pause`, then signals every run waiting on a `.../pause-wait-K`
  step by `--run <id> --wait <name>` (found through `t3 workflow list` and `show`): the CLI's
  `--workflow --channel` form wakes one waiter only. A failing signal or listing does not fail
  `cf unpause`. A run between its check and the opening of its wait is not woken and notices within
  the cap.
- **Versions.** cf@2 and cf@3 keep `<n>/pause?` and `<n>/paused` exactly (a live run may sit on that
  sleep); they sleep out their timer. Keep both registered until `cf ls --all` shows none of their
  runs unfinished (L54). New runs, `cf add` and the `cf-debt` feeder start on cf@4.
- **Rollback.** Remove the cf@4 registration (no run may be unfinished on it) or start on `cf@3`;
  `cf unpause` then wakes nothing and prints `0 waiting runs woken`.

Reason: tech debt `unpause-does-not-wake-sleeping-runs`; T-0137.

## L58 — The operator's global `CLAUDE.md` and output style live in the `~/.t3` volume and are linked at start

Agents in the container read `~/.claude/CLAUDE.md` for the operator's global rules. `~/.claude` is an
image layer (GSD is installed there), so a file copied in with `docker cp` is lost on recreate, and
mounting a volume over the directory would shadow the GSD files baked into each image.

- **Rule.** If `~/.t3/CLAUDE.md` exists at start, the entrypoint links `~/.claude/CLAUDE.md` to it
  and logs `factory-entrypoint claude-md: linked ~/.t3/CLAUDE.md`. Without the file nothing is
  linked and agents see only each repo's own `CLAUDE.md`/`AGENTS.md`.
- **Output style.** Same rule for `~/.t3/strict-realistic-agent.md` -> `~/.claude/output-styles/`
  (log `factory-entrypoint output-style: linked ...`). The image pins
  `/etc/claude-code/managed-settings.json` to `{"outputStyle":"strict-realistic-agent"}`: managed
  settings outrank user and project settings, so a repo cannot turn it off. A missing style file is
  ignored by `claude` (checked: `no-such-style` answers normally). Style files are private, so they
  are not in the image.
- **Install or change.** `docker cp CLAUDE.md factory-<name>:/home/factory/.t3/CLAUDE.md`; takes
  effect for new sessions at the next start (link) or at once if the link already exists.
- **Not chosen.** A per-instance bind mount (needs a new compose variable and fails `up` or mounts
  an empty file for instances without one); baking the file into the image (private rules in git).
- **Rollback.** Delete `~/.t3/CLAUDE.md` and `~/.claude/CLAUDE.md`, or revert the entrypoint block.

## L59 — Every external system sits behind a port with a contract; tsc, dependency-cruiser and ESLint enforce it (amends L51, L52)

T3 0.1.12 and the other systems (GitHub, git, Telegram, Claude transcripts) change on their own
schedule. cf calls them from `cf.ts` (1060 lines) and `lib/policy.ts` directly, there is no type check
of the workflow files, and the cf body has no tests; the four YOLO bugs of 2026-11-26 were found by
live runs.

- **What.** Each external system gets one narrow typed adapter under `t3/workflows/lib/ports/`
  (`engine`, `t3cli`, `github`, `git`, `notify`, `transcripts`, `shell`, `host`). Pipeline logic
  (`pipeline.ts`, `policy.ts`, `watch.ts`, `budget.ts`, `debt.ts`, `livecheck.ts`) imports interfaces
  only; `cf.ts` and `cf-watch.ts` wire them. Results and errors are values; secrets are read only inside
  adapters. One contract suite per port runs against the fake and the real adapter. Enforced in
  `make verify` by exactly pinned `tsc --noEmit --strict` (`t3/types/t3.d.ts`), `dependency-cruiser` and
  ESLint (`no-restricted-globals`, `no-restricted-syntax`), plus `mypy --strict` and import-linter for
  the Python `cf` package (task 11); tests are kept real by mutation testing (Stryker now, mutmut
  with the Python package in task 11) with a kill threshold in `make verify`, outcome-only scenarios, fakes that pass the real contracts, a replay of
  real bugs, and a red-first pipeline step for fixes; `make contract.live` runs after each merge (a failure is an alert and a YOLO
  hold). GitHub goes through `T3.pullRequests` where it covers, `gh` for the gaps. One live `cf`
  version: an old one is removed as soon as it has no unfinished run. `cf-debt` stays next to `cf`.
  Design and task plan: `docs/design/cf-ports.md`.
- **Tooling (task 0).** `t3/package.json` holds only exact-pinned devDependencies (npm, `npm ci`, committed
  lockfile): `typescript`, `dependency-cruiser`, `eslint` + `typescript-eslint`, `@stryker-mutator/core` +
  `@stryker-mutator/tap-runner` (runs `node --test` files), `fast-check`, `@types/node`. Nothing in
  `t3/package.json` is deployed: `make t3.deploy` copies the same files as before. `make verify` runs `tsc`,
  ESLint, dependency-cruiser, incremental Stryker (`thresholds.break`) and the `lib/` branch-coverage floor
  (`node --test --test-coverage-branches`); `make t3.mutation` is the full Stryker run.
- **Why.** An upgrade of T3 or another system then means fixing adapters and re-running contracts,
  never touching pipeline logic; the checks are standard tools, not home-made ones.
- **Not chosen.** B: keep the code as is and write an upgrade runbook (nothing catches a changed
  vendor shape before a live run). C: leave the T3 engine (contradicts L51; the engine is the part we
  do not want to rebuild).
- **Rollback.** Per task: each adapter task is one commit and is reverted on its own; the tooling tasks
  are removed from `make verify`. A cf version with live runs keeps its steps (AGENTS.md), so a revert
  never needs a journal migration. Return to the layout of L51/L52 by reverting the tasks in reverse
  order.

Reason: `docs/design/cf-ports.md`, approved by the operator 2026-11-27; T-0139.

## L60 — cf@6: a fix must come with a test that fails on the base (amends L59)

L59 asked for a red-first pipeline step (docs/design/cf-ports.md 4a, item 5): a rule in a brief is not a
guarantee that a bug fix has a test that reproduces the bug.

- **What.** The spec has `kind: "fix" | "change"` (optional in the schema, missing = `change`, so journals
  of older runs replay). cf@6 adds the step `red-check-<c>-<r>-<i>` after verify (and e2e) in the cycle:
  the test files the branch added or changed against `origin/<base>` (`GitPort.changedFiles`) are copied
  into a temporary detached worktree of `origin/<base>` and run one by one through the shell port; each is
  `fails`, `passes`, `errors` or `unrunnable` on the base. The pure `redCheckVerdict(kind, results)` in
  `policy.ts` returns `pass` or `send-back`. A `fix` passes with one file that fails on the base; an
  `errors` result counts only for a NEW file (it imports a module the base lacks: red for the right
  reason), not for a changed one (which broke for another reason). A `change` always passes; the results
  are logged. A send-back is a failed gate of the verify loop: the implementer gets "no test reproduces
  the bug", bounded by `maxVerifyFixes` and the review rounds. `errors` is a non-zero exit whose output
  shows a file that did not load or a missing runner (ASSUMPTION: matched by `LOAD_ERROR` in `policy.ts`).
- **Missing npm package (T-0155).** The temporary worktree has no `node_modules`, so a new test importing a dev
  dependency (fast-check, eslint) would error on the base and count as red. Two guards: `classifyBaseRun` gives
  node's `Cannot find package '<bare name>'` its own outcome `missing-dependency`, which `redCheckVerdict` never
  counts as red (a missing repo path, `Cannot find module '/path'`, is still `errors`); and the red check
  symlinks `t3/node_modules` (and `./node_modules`) of the branch worktree into the base worktree when the
  lockfile is identical on the branch's HEAD and on `origin/<base>`, so the test really runs there. Different
  lockfile: no link, the package stays missing, not red. No `npm ci` on the base (slow, needs the network).
- **Test command.** The repo config has an optional `testCommand` (`{{file}}` = the quoted path); `null` or
  missing = built in: `node --test <file>` for `*.test.ts`, `uv run pytest <file>` for Python tests. A file
  with no known runner is `unrunnable` and never counts as red. `verifyCommand` cannot be used: it is the
  whole gate, not one file.
- **Version.** cf@5 and cf@6 are one body in `lib/pipeline.ts` switched by `version` (cf@5 path unchanged,
  `cf@5.steps.json` unchanged, new `cf@6.steps.json`); `cf add` and `cf-debt` start cf@6. cf@4 was
  removed: `t3 workflow list --json` showed no unfinished cf@4 run. cf@5 was removed the same way (T-0160): the switch is gone and the red check always runs.
- **Not chosen.** Asking the agent for a red test in the brief only (no guarantee); running the whole
  `verifyCommand` on the base (a fix always fails it for other reasons too and says nothing per file).
- **Rollback.** Revert the commit; live cf@6 runs would then be unregistered, so first let them end (`cf ls`),
  or keep cf@6 and set `kind` of every spec to `change` (never sent back).

Reason: `docs/design/cf-ports.md` task 3b; T-0152.

## L61 — cf starts and inspects the product's own Compose stack on the host Docker daemon (amends L10, L46, L48, L53, L54)

cf verifies a task with commands and an acceptance agent, but no agent starts the product and looks
at it running. The operator wants agents to build, start, exercise and stop the product's real
Compose stack at the task commit, and again on the merged base.

- **What.**
  - *Image.* The factory image gains a pinned Docker CLI, Compose plugin and Buildx plugin (Docker's apt
    repository; without Buildx, Compose uses the classic builder, which rejects `RUN --mount`). Without a socket they do nothing.
  - *Opt-in per instance.* A separate Compose override, switched on from the instance `.env`,
    mounts the host's Docker socket, adds the socket's group, and backs the worktree roots (task
    worktrees, the post-merge worktree) with host bind mounts at the same absolute path on the host
    and in the container. An instance without the switch renders exactly as before; a rebuild alone
    gives no instance host Docker access.
  - *Product stack.* The product runs as a second Compose project on the same daemon, one unique
    project name per run. cf joins the network of the service under test, uses service DNS names
    and leaves the network before `down`.
  - *Setup.* No fixed per-repo command vocabulary: cf uses the project's own Compose setup. An
    ambiguous one (several files or profiles, no readiness signal) is proposed by the agent,
    confirmed once by the developer and saved in `config/repos/<repo>.json` (Compose file, profile,
    readiness signal, timeouts). No silent guess.
  - *Pipeline.* New behaviour is cf@7 behind a per-repo switch, default off; cf@6 keeps its steps.
    Before the merge: start at the task commit with a bounded timeout, the acceptance agent gets
    the endpoints, teardown on verdict, error, timeout and cancel. Orphaned cf-owned projects are
    removed at start. Runs whose setup defeats project-name isolation (explicit container names,
    fixed host ports, external networks or volumes; read from `docker compose config`) are
    serialized. A configured runtime that cannot start is a failure, never a pass.
  - *After the merge.* For a repo with the switch on, every merge path (YOLO, human answer, merge
    seen on GitHub) is followed by a live check of the actual merged base SHA: the change is live,
    it works, baseline behaviour holds. Failure reuses L54: revert PR and repo hold. The workflow
    never merges the revert PR.
  - *Port.* Docker sits behind a port with a fake, a contract suite and a `docker` live scene that
    prints `skipped` where Docker is absent (L59).
- **Secrets.** The project's env file stays outside the worktree and git (`/run/project.env`, L46).
  Agent rules forbid reading env files and `/run/secrets`, dumping `env` or `docker inspect`, and
  `prune`. Known secret values are redacted from what cf saves (journal, logs, prompts, PR body).
  These guard against accidental reading and publication. They are not an access control.
- **Amends.**
  - L10, L53: on an instance with the override the container is no longer the boundary. Agents
    hold the host daemon, and worktrees live on the host filesystem.
  - L46: one instance per project stays the unit, but a socket-enabled instance can reach every
    other container on that daemon, other factory instances and their secrets included.
  - L48: a runtime check may run the product with the project's own env file, so it may call real
    external services. The e2e-test rule (own sandbox, local stubs) is unchanged.
  - L54: with the switch on, the post-merge check runs after every merge path, not only YOLO.
- **Why.** A green suite is not a running product. The host is treated as expendable, so machinery
  that isolates the agent from it buys little and costs setup on every repo.
- **Not chosen.** A VM or nested Docker per task (slow, heavy, breaks bind mounts and caches); a
  Compose validator or a fixed command vocabulary (every repo would need porting); a metarepo; a
  credential proxy (the goal is accident guards, not confidentiality).
- **Residuals.**
  - Socket access is root on the host. The realistic path is prompt injection (a page opened in
    chromium, a dependency README, issue text), not a "malicious agent". On a `yolo: true` repo no
    person stands between the injected text and the host.
  - On a shared daemon an agent can destroy unrelated containers and volumes (`system prune`,
    `down -v`). "Never delete unowned" is cf's own code plus prompt text, nothing more.
  - "The host holds no personal or unrelated secrets" means a dedicated machine, a VPS, or a VM the
    developer creates. cf does not create or manage it. A daily laptop does not qualify.
  - The agent can read the project env file, cf's own GitHub, Claude and Telegram tokens, and any
    product container's environment. Redaction covers only values cf knows and only what cf saves.
  - A project env file with production or paid credentials makes every runtime check a production
    or paid call. The developer supplies dev credentials; cf cannot tell the difference.
  - The override hides worktrees already on the `t3-home` volume: switching it on needs a drained
    instance and a copy. UNVERIFIED until the `spike` instance: a host bind nested inside the
    `t3-home` mount, Compose bind sources resolved from a worktree, and whether two socket-enabled
    instances can share one host (same worktree path). Until then: one such instance per host.
  - This container has no Docker: `make verify` proves decisions (policy tests, fake-engine
    scenarios), not the Docker lifecycle. The switch stays off for every real repo until the live
    test on `spike` passes; its results are recorded here.
  - The image change is under `infra/factory/`, so `update.sh` skips it; the operator applies it.
- **Rollback.** Switch the repo's runtime off: cf@7 then runs as cf@6 does. Remove the override
  from the instance `.env` and recreate the container (copy worktrees back first, with no live
  run). The Docker CLI in the image is inert without the socket. Removing cf@7 from `cf.ts` is safe
  only with no unfinished v7 run.
- **As built (2026-11-27, T-0169, T-0174, T-0176, T-0178, T-0183; smoke PR #57).** What differs
  from the text above, and what the tasks added:
  - Host paths are fixed: `/home/factory/.t3/worktrees` and `/home/factory/cf-live` (`CF_LIVE_ROOT`),
    owned by uid 1000. The switch is `INSTANCE_HOST_DOCKER=1` plus `INSTANCE_DOCKER_GID` in the
    instance `.env`. The post-merge worktree of a runtime-on repo lives under `CF_LIVE_ROOT`, not `/tmp`.
  - The setup is the hand-written `runtime` block of `config/repos/<repo>.json`. **Not built:** an
    agent that proposes an ambiguous setup for the developer to confirm
    (`docs/ideas/2026-11-27-runtime-setup-proposed-by-agent.md`). Until then an incomplete block
    stops the run; nothing guesses.
  - Readiness is the Compose healthcheck (`up --wait`) or the explicit `"running"`. An HTTP probe
    is not built (`docs/ideas/2026-11-27-runtime-http-readiness-probe.md`).
  - The post-merge check has three outcomes: `pass`; `broken` (revert PR and hold); `cannot-judge`
    (no Docker, no host-visible root, the merge commit not on the base, an agent error): hold
    without a revert PR, because nothing shows the base is broken. It runs on the tip of the base,
    so a later commit that broke the base can be blamed on this PR: read the evidence before
    merging a revert PR.
  - The runtime path is also in cf@8 (L62): every version from 7 on has it.
  - Residual, redaction: T3 journals what an agent returns before cf sees it, so the journal copy
    of an agent's own report is not redacted. cf redacts only what it writes itself.
  - Residual, fixtures: the daemon's outputs in `t3/tests/fixtures/docker/` are hand-written
    (`docs/tech_debt/active/2026-11-27-docker-fixtures-are-hand-written.md`). Unknown until the
    live test: what `up --wait` does with a service that exits 0, and whether `onEnd` runs on a
    cancel.
  - Live test on `spike` (`docs/guides/t3-workflows.md`, "Live test of the runtime on a Docker host"),
    2026-11-28, Docker 29.10.1 client / 29.10.0 daemon, image at origin/main of that day: **steps 1 to 5 passed;
    step 6 partly.** `make factory.build` 40 s (one timed run, after a cache prune); the idle `spike` container
    453.8 MiB RAM, 34 PIDs. Not measured: RAM during a task, `docker system df`, `docker inspect`.
    - Step 1: `host-docker: on`, `docker ps` inside the container works, a file under `/home/factory/cf-live`
      is visible to a host `docker run` bind.
    - Step 2: `contract.live SCENES="docker smoke-product"`: 2 passed, 0 skipped; no `cf-spike-*` project left.
      It first failed twice, both fixed: the smoke `web` service declared no port (`expose: ["8080"]` added,
      smoke PR #97), and the Makefile's instance selector shadowed the runtime `CF_INSTANCE`, so stacks were
      named `cf-radar-*` on `spike` (#155).
    - Step 3: T-0102 (spike numbering) `rt-plan`, `rt-start`, `accept`, `rt-stop`, merge (smoke PR #99),
      `pm-base`, `pm-start`, live check `verdict pass`, `pm-stop`; completed, no stack left.
    - Step 4: T-0103 replaced the page; the pre-merge acceptance passed it (the baseline is checked only after
      the merge), the live check said `broken` (body `<p>maintenance</p>`), revert PR (smoke #101) opened and
      not merged by the workflow, hold set; the operator merged the revert and unheld.
    - Step 5: a hand-started `cf-spike-pre-deadbeefdeadbeef` was removed by `rt-orphans` (`orphan stopped`),
      `unowned-probe` was left running; `docker restart factory-spike` during T-0104 replayed the run without
      a second stack; it ended merged (smoke #106), `verdict pass`, no `cf-spike-*` project left.
    - Still unknown: what `up --wait` does with a service that exits 0, and whether `onEnd` runs on a cancel.
    - Seen: every replay logs the journaled runtime lines again (`plan ready`, `start started`), so the log
      shows one start per replay although the daemon saw one.

Reason: operator decision (2026-11-27); `docs/ideas/2026-11-27-run-products-from-cf-tasks.md`.

## L62 — cf@8: a refused YOLO merge is read inside the merge step (amends L54, L59)

L54's amendment (T-0113) journaled the merge as `step.try` `yolo-merge-<k>` and, after a refusal, a second
step `yolo-merge-state-<k>`: T3's `act` failure can only be caught by a step, so the verdict on the refusal
needed a step of its own. The GitHub port (L59) then had to know the names of two pipeline steps, and policy
kept `mergeOutcome`, the reader of the state JSON that cf@5 and cf@6 journaled there.

- **Probed, 2026-11-27, T3 0.1.12, throwaway second T3 server** (`t3/tests/live/`, section 4 of `docs/design/cf-ports.md`):
  inside a step body a try/catch around `yield* T3.pullRequests.act(...)` does **not** catch a refused `act` (the step
  fails); `Effect.match`, `Effect.exit`, `Effect.result` and `Effect.catch` do, and the failure carries GitHub's text
  (`Could not merge the pull request: ... GitHub said: ...`). `Effect.either` and `Effect.catchAll` do not exist (Effect v4).
  The engine port gained `attempt`, built on `Effect.match`; the `github` live scene runs it on a real refusal (a second merge of a merged PR).
- **Decision.** cf@8 merges in one journaled step `yolo-merge-<k>`: the attempt, the refusal and the read of the PR happen
  inside it (`GitHubPort.mergeInOneStep`), and its journaled value is the verdict (`merged | conflict | failed`, with GitHub's
  refusal text). cf@8 has no `yolo-merge-state-<k>`. New runs start on cf@8 (`cf add`, `cf-debt`).
- **cf@6 and cf@7 are unchanged** (same step names, kinds and order; their snapshots are untouched): `merge`, `mergeVerdictText`,
  `journaledMergeOutcome` and the state-JSON reader `mergeOutcome` stay until `cf ls --all` shows no unfinished cf@6 or cf@7
  run. Then the cf@6/cf@7 branch is deleted with the registrations (debt item `2026-11-27-yolo-merge-state-step-redundant.md`).
- **Rollback.** Register `cf` with `version: 7` as the definition `cf-debt` and `cf add` start (and drop the cf@8 registration once no
  cf@8 run is unfinished): runs of cf@7 replay as before. A cf@8 run in flight finishes on cf@8, so keep its registration until `cf ls` shows none.
- **Not chosen.** Editing cf@7 in place (three runs of it were live: a replay would not find `yolo-merge-state-<k>`); a
  second step inside cf@8 "for symmetry" (it would only restate the verdict).

Reason: debt item `2026-11-27-yolo-merge-state-step-redundant.md` (T-0154), re-queued as T-0182 after cf@7 landed.

## L63 — Watcher is a role (skill) played on a schedule by `cf-watcher`; shifts from config, manual override in the store (supersedes L49 for gate answering)

T-0188 and T-0189 waited about 3 h on the spec gate: a chat session played "watcher" from an ad-hoc prompt and its
scheduled tasks never fired. L49 (manager agent at gates) was dropped with the v1 runner and `cf-watch` only alerts.

- **Role.** `.ai_skills/watcher/SKILL.md` is the one script. Any session (the clock's agent, Codex, a manual chat) plays it
  identically. It approves spec and plan gates, answers `revise` grounded in this log when the agent asked questions,
  retries a failed step once (counted from `pauses` in `t3 workflow list --json`), clears a proven false red, restarts a
  deferred item, and files and merges debt work when the feeder is empty. What it hands to the human (host, credentials,
  external blockers) is a list in the shift report, never a blocking question.
- **Clock.** **Superseded by L64** (one thread per shift, the tick only wakes it). What L63 decided, for history: `t3/workflows/cf-watcher.ts`, `every("20 minutes")`. A tick reads the shift (pure `shiftAt`, `lib/policy.ts`) in a
  `step.try`; without an open shift held by `cron` it ends `stop("no open shift")` (never `skip`: the runs stay visible).
  Otherwise one `agent.try` plays the skill, model from `config/watcher.json`, `timeout` 15 min: shorter than the interval, so
  a run ends before the next tick and the body has no `sleep` or `wait`. A failed agent ends the run as data and never pauses it
  for a person. `daily` is not used for shift start: a `daily` missed by more than 10 min is skipped, so a restart would lose the shift.
- **Shifts.** `config/watcher.json` = `{ instanceId, model, shifts: [{ name, from, to }] }`; the time zone is the one of
  `config/alerts.json`. `from` is inclusive, `to` exclusive, `from > to` wraps midnight, the first matching shift wins. A shift's
  date is its start date in that zone (a night shift keeps one key across midnight). A malformed file ends the tick `stopped`
  with the reason.
- **Store** (T3 store, no new `cf` command; the human uses `t3 workflow store set`):
  `cf/shift/watcher = {until, holder}` is the manual override until `until` (`until` may be left out: no expiry); `holder` is `cron`, a thread id (a manual session plays
  the role) or `none` (off). One holder acts at a time; an expired override falls back to the schedule.
  `cf/watcher/log/<shift>/<date>` holds the typed entries `{at, item, action, outcome}`: each tick was a fresh thread with no
  memory, so the next tick and the next shift read the log, and unresolved items carry over (L64: the shift thread keeps its own context; the log is what a restarted thread and the next shift read).
  `cf/watcher/report/<shift>/<date>` is the shift report with its "for the human" list; the first tick of a later shift writes
  the report of an ended shift that has none.
- **Guardrails.** `.claude/settings.json` denies force push (`--force*`, `-f`, a `+refspec`), `git reset --hard` and edits under `~/.t3/workflows/config/**`.
  **Prompt-only, not enforced by a rule:** the watcher never merges a revert PR and never approves a task with an external
  blocker (for example T-0159, T-0170, T-0175). A permission rule cannot tell those PRs and tasks apart from the ones it may
  touch, so only the skill text holds them; the shift log is how a violation is found.
- **Evidence** (`cf-watch`, 409 ticks over 34 h): the next tick is the previous run's start plus the interval, the largest gap
  was 335 s, and the T3 restart on 2026-11-27 14:21 did not break the sequence (14:19:29, 14:24:29). Not verified: a run longer
  than the interval; the 15 min timeout avoids it.
- **Probed, 2026-11-28, T3 0.1.12, throwaway second T3 server** (own `--base-dir`, `cf-watcher.ts` and the tree's `lib/` in its
  `workflows/`; the live factory untouched): the file registers `cf-watcher@1`; a tick with `cf/shift/watcher = {"holder":"none"}`
  (no `until`) or a thread-id holder ends `stopped` `no open shift`; with holder `cron` the body reaches `agent.try`, and an agent that
  cannot start (project path missing) ends the run `stopped` `watcher agent failed: ...`, `pauses` 0; an override entry that does not fit
  its schema (`{"until":5}`) ends `stopped` `cannot read the shift: ...` (`step.try` turns the decode failure into data); a `watcher.json`
  without `model` ends `stopped` with the reason. Not probed: an agent that starts and runs the skill (it spends a real turn); that is the
  operator's first live shift after `make t3.deploy`.
- **Not chosen.** A watcher inside `cf.ts` (the pipeline must stay free of operator policy); a `daily` shift clock (see above);
  a `cf` command for the override (the store CLI is enough); a blocking question to the human (the point is that nobody waits).
- **Rollback.** Set `cf/shift/watcher` to `{"until": "<far future>", "holder": "none"}`, or delete `cf-watcher.ts` from
  `~/.t3/workflows` (deploy drops a top-level file the tree no longer has). Nothing else reads the keys above.

Reason: operator decision (2026-11-28); implements `docs/ideas/done/2026-11-26-cf-manager-agent.md`.

## L64 — Watcher: one thread per shift, the tick wakes it (supersedes the Clock bullet of L63)

L63 ran a fresh agent per 20-minute tick: a `workflow:` thread that lived 1-2 minutes, had no memory and gave the human no channel. The
human decided (2026-11-28): one agent holds the whole shift (day, night); the tick only wakes it; the human chats with that thread.
Shifts, the manual override (`cf/shift/watcher`), the shift log and the shift report of L63 stay as they are.

- **Thread.** One ordinary T3 thread per shift, started with `t3 thread start` (project = the code-factory checkout of
  `config/repos/code-factory.json`, `--provider`/`--model` from `config/watcher.json`, title `cf-watcher: <shift> <date>`, first message =
  `watcherStartBrief`). Its id is the string at the store key `cf/watcher/thread/<shift>/<date>`.
- **Tick.** `cf-watcher@2`, `every("20 minutes")`. After the same `shift` step as before (no open shift held by `cron` ends `stopped`,
  `no open shift`), one `thread` step does all the thread I/O and the key read/write, and the run ends at once; the tick never runs an
  `agent` step and never waits for the watcher's turn. The decision is the pure `threadAction` (`lib/policy.ts`, table test), the I/O is
  `lib/watcher-thread.ts` on the `t3` CLI port; the whole tick body is `lib/watcher-tick.ts` on the engine port, run on the fake engine in the tests (`startThread`, `showThread`, `sendThread` of `ports/t3cli.ts`; the host port is files and
  environment only, it spawns nothing):
  | the tick sees | action | the run |
  |---|---|---|
  | no key for the shift | `start`: new thread with the full brief, key written | ends with the text `started thread <id> ...` |
  | key, thread idle | `wake`: `t3 thread send <id> "wake: tick at <iso>"` | ends with `woke thread <id>` |
  | key, thread in a turn (a human, the previous wake) | `skip-busy`: nothing sent, so wakes never queue up | `completed`: `thread <id> is in a turn; no wake sent` (no cf-watch alert, T-0206) |
  | key, the server says the thread is gone | `restart`: new thread, key overwritten, logged | ends with `restarted thread <id> ...` |
  | key, the server could not be asked (down, timed out) | `skip-unreadable`: nothing started | `stopped`: `thread <id> cannot be read, not replaced: ...` |
  | `start` or `send` fails | none | `stopped` with the reason |

  The key is read first inside the step and written right after a start, so a replay of a step that has not been journaled never starts a
  second thread for the shift. A crash between `thread start` and the key write would start a second thread on the retry: the outcome line
  with the thread id is logged before the write (`cf-watcher: shift <s> <d>: started: started thread <id>`) so the first one is found in the log.
- **Narrowing of the task text.** "Gone / unreadable: start a new one" is split: only `gone` (the server answers that the thread is
  not found / no longer available) restarts. A server that cannot be asked may have a live watcher in that thread; a second watcher would answer
  the same gate twice, so that tick stops and the next one asks again (stability over speed).
- **Busy and idle** (`isThreadIdle`): idle = `status` in `completed`, `failed`, `interrupted`, no active run and no open request; every other
  status, including one nobody has seen, is busy.
- **Shift end.** The clock wakes a thread only while its shift is open, so a finished shift's thread is left alone and idle (it is not
  archived). The skill's "a wake after `to`" rule only covers a late or queued wake. The next shift's thread writes the report of the ended one (L63).
- **Human messages.** A message typed into the thread counts as "a human asked for it in this shift" (skill section 3: config changes). It never
  allows a revert-PR merge, a force push, or host work. The thread acts for `cron` only while no live override names someone else (skill section 0).
- **cf-watcher@1.** Its body (one agent per tick, `WATCHER_AGENT_TIMEOUT`, `watcherBrief`) stayed registered **without the trigger** until its
  last run had ended (runs last under 15 minutes). Deleted 2026-11-28 (T-0212), with its two policy exports, once `t3 workflow list` showed no
  unfinished v1 run. Probed 2026-11-28 on a throwaway second T3 server
  (own `--base-dir`; one file with `cf-trig-probe@1` without a trigger and `cf-trig-probe@2` with `every("1 minute")`): over 3 minutes
  only version 2 ran, once per interval (`trigger:cf-trig-probe/every:60000:<time>`), version 1 never. Not probed: a trigger change under a v1 run
  that is still in flight (a run does not carry its trigger).
- **Alerts.** `cf-watch` alerts on a `stopped` cf-watcher tick other than `no open shift` (T-0206). A busy thread (`is in a turn`)
  is a normal tick: it ends `completed`, so chatting with the watcher raises no alert.
- **Probed on a throwaway second T3 server, 2026-11-28** (own `--base-dir` and `T3CODE_HOME`, the tree's `cf-watcher.ts` and `lib/`, a
  config with an always-open shift; the live factory untouched, server and directory removed after): the file registers `cf-watcher@1` and
  `cf-watcher@2`; a tick ran the steps `shift` and `thread` and ended `completed` with `started thread mcp:... for shift all 2026-11-28`; the
  key `cf/watcher/thread/all/2026-11-28` held that id; the thread was titled `cf-watcher: all 2026-11-28` and `full-access`; the next tick
  found it (its turn had `failed`: the throwaway server has no login, which counts as idle) and ended `completed` with `woke thread ...`, and the
  thread held the message `wake: tick at <iso>` as its second user message. Not probed there: a busy thread and a gone thread on the real
  engine (no login, so no turn stays running); both are covered on the fake engine (`t3/tests/watcher-tick.test.ts`).
- **Spike, 2026-11-28, T3 0.1.12, the live server** (one thread created by me, `T-0204 spike (delete me)`, `mcp:6f7178f4-...`; there is no
  `t3 thread delete`, it is left for a human to archive; nothing else was touched):
  (a) *Runtime mode.* `t3 thread start` has no runtime-mode flag. A thread started with it in the code-factory project got `runtimeMode:
  "full-access"` (`t3 thread show --json`, `t3 thread list --json`), as do all 335 threads of that project, and it ran `gh --version` and
  `t3 workflow store list` without an approval. So the project's default is full-access and nothing more is needed; if that default is ever
  changed the watcher thread loses `gh`, `git` and store access without any error in the tick (`ThreadInfo.runtimeMode` is read by the port, not
  checked by the tick).
  (b) *Busy and idle.* `t3 thread show <id> --json` has `thread.status`, `activeRunId` and `pendingRequestCount`. During a turn: `running`
  with `activeRunId` set. While a background shell task of that thread is pending (a `sleep 20` the agent started) the turn is over but the thread
  reads `waiting`, `activeRunId` null; the next run starts when the task ends. At rest: `completed` (threads on the server also show `failed`
  and `interrupted`). A thread id that does not exist: `show` exits 1 with `Thread <id> is no longer available.`, `send` exits 1 with `Thread
  <id> was not found.` (the port treats both as `isMissing`). `t3 thread send` to an idle thread started a new run at once; a send to a busy
  thread is documented to become its next turn and was not probed, the tick never does it.
  (c) *UI.* The thread is listed by `t3 thread list --project <path>` (`createdBy: agent`, `creationSource: mcp`) with an app link and the title
  given by `--title`. Not looked at in the browser by the spike: that a message typed into it in the UI is answered is the last check of the
  task's done-when, on the first live shift.
- **Not chosen.** A thread per tick (L63: no memory, no channel for the human); a watcher agent kept alive by a workflow step that waits
  between ticks (a step would hold the whole shift and a reload re-runs it); `thread send --wait` from the tick (the run would sit in the
  turn and pile up behind the next tick); a `cf` command for chatting (the T3 UI thread is the channel).

## L65 — Watcher feeds code-factory and enji-guard-radar: debt it files, and ideas the human marked `Ready: yes` (amends the feeder rule of L63, L64)

> Amended by L74: the repos fed are the ones with `debt.enabled: true` in the instance's repo configs, not the two named here.

The human wants cf to keep working on enji-guard-radar with nobody around (decided 2026-11-28). The "feeder empty" rule of L63 filed debt for
code-factory only. Radar's `docs/tech_debt/active/` is nearly empty, it has two ideas and `debt.enabled: false`.

- **Ready marker.** An idea in `<repo>/docs/ideas/*.md` is ready for a task when the file carries a line exactly `Ready: yes`. Only the
  human sets it; the template field defaults to `Ready: no` (`docs/ideas/TEMPLATE.md` in both repos, so both read the same). The watcher never writes into an idea file.
- **Empty.** A repo (code-factory or enji-guard-radar, no other) is empty when `cf ls` shows no live run of it and none queued. Then, in this order:
  1. a ready idea with no fed key becomes one task: `cf add <repo> "<idea title>" --brief <idea file text>`;
  2. otherwise the watcher reviews that repo's code, files 3-4 debt items from the repo's `docs/tech_debt/TEMPLATE.md` (`file:line` evidence, `Severity:`/`Effort:`),
     checks one by hand, opens a docs PR and merges it once checks pass; `cf-debt` queues them where the repo config has `debt.enabled: true` (set by the human, as `maxQueued`).
- **Once only.** The idea-to-task link is durable state in the T3 store: `cf/watcher/fed/<repo>/<idea file name>` = `{task, run, at}`, written in the same
  pass as the `cf add`; an idea with a key is never added again. A human re-feeds an idea by deleting its key. `cf add` is keyed by a hash of repo, title and brief
  (`cf/<repo>/<hash>/`, T3's `--key`, which starts a run once as for `cf-debt`; not probed for `cf add` on the live server), so a pass that crashes between the `cf add` and the key write and repeats the add with an unchanged idea should not start a second run.
- **Templates in the other repo.** enji-guard-radar's `origin/main` had neither `docs/ideas/TEMPLATE.md` nor `docs/tech_debt/TEMPLATE.md` when this was logged.
  Both were added by radar PR #77 (merged as `279139b`). The skill's fallback still applies to any other repo without the templates: its first debt pass adds them, copied from code-factory's (skill section 2).
  Ideas feed without a template (only the `Ready: yes` line is read).
- **Task id.** `T-NNNN` is allocated by the workflow's `id` step after the start, so the key is written only once the run's title in `cf ls` carries it; never with a guessed task.
- **One fed task per pass.** Across both repos. A feature still goes through the normal spec gate (radar is `yolo`: an auto gate still stops on
  open questions, and the watcher leaves product questions for the human, section 2 of the skill). The watcher never invents product features.
- **Where.** The skill alone (`.ai_skills/watcher/SKILL.md` sections 1 and 2); no code in `lib/policy.ts`: the choice is two list reads and one `cf add`, and a
  pure function would only restate the skill's text. Revisit if a third repo or a ranking of ideas is wanted (both out of scope here).
- **Not chosen.** A marker in the file name or the front of the idea (a rename moves the key); the watcher marking an idea as fed in the file (the human owns it);
  a new `cf` command for feeding; feeding repos other than these two.
- **Rollback.** Revert this entry and the skill section; `cf/watcher/fed/*` keys are read only by the skill, delete them with `t3 workflow store delete`.

Reason: operator decision (2026-11-28), task T-0209; builds on the one-thread-per-shift skill of L64.

## L66 — The update timer fast-forwards the root checkout's `main` (amends L31)

cf merges every PR on GitHub, so nothing advanced `/factory/repos/code-factory`'s local `main`: 12 commits behind on 2026-11-28, and `make` from the root,
`AGENTS.md` and `.ai_skills/` read from it were stale (T-0220). L31 said the update never touches the host working tree; this is its one exception.

- **Where.** `infra/factory/sync_root.sh`, run by `update.sh` right after its `git fetch origin main` and before every skip exit, so every 5-minute pass
  syncs, also when the image is current or the diff has no cf change. It runs under the update lock.
- **When.** Only when the root is on `main`, has no uncommitted tracked change (untracked files are ignored; `--ff-only` refuses to overwrite one), local `main` is an ancestor
  of `origin/main`, and the `HEAD..origin/main` diff does not touch `infra/factory/` or change the `Makefile` beyond the `t3.*` targets
  (`makefile_scope.awk`, fail closed). Then `git merge --ff-only origin/main`. Otherwise the root is left untouched and one line says why
  (`factory-update root: skip: ...`: other branch, detached HEAD, dirty, diverged, infra/factory, Makefile, cannot read or compare).
- **Why those skips.** The sync would otherwise rewrite the host's own `update.sh`, `compose.yaml` and `factory.*` targets with nobody looking, which is
  what the L31/L52 "update by hand" rule exists to stop. The sync therefore never rewrites the running `update.sh`.
- **Failure.** A sync problem never changes the rebuild, restart or rollback decisions or the exit code of the pass. No reset, merge commit, stash or force.
- **Diverged root.** `make worktree.land` squash-merges into the root's current branch, so a root that landed work diverges and is skipped (`diverged`)
  until a human resolves it. Closed by L67: `worktree.land` is removed.
- **Not chosen.** `worktree.new` refusing a root behind origin (only that target is fixed; `AGENTS.md`, `.ai_skills/` and the other targets stay stale); the skills
  reading origin's files (same).
- **Operator step.** This change touches `infra/factory/`, so the sync skips it: pull the root by hand once after merge (`git -C /factory/repos/code-factory pull --ff-only`).
- **Rollback.** Delete the call in `update.sh` (the `sync_root.sh` block) and revert this entry; a root already advanced is a plain `main` of `origin/main`, nothing to undo.

Reason: operator decision (2026-11-29), task T-0220; amends L31 and builds on the L52 skip rules.

## L67 — `make worktree.land` is removed; branches land through GitHub PRs (amends L66)

`worktree.land` squash-merged `agent/<slug>` into the root checkout's current branch and committed there. cf merges every PR on GitHub, so a root that landed work this
way had a local `main` with commits `origin/main` lacks, and the L66 root sync logged `skip: diverged` on every pass.

- **Options.** (a) Remove `worktree.land` and what exists only for it. (b) Keep it, but make it push `agent/<slug>` and open a PR. (c) Leave it and document the divergence.
- **Chosen: (a).** The operator does not use it and cf never calls it (operator decision 2026-11-29, watcher thread); (b) would duplicate the cf pipeline's PR flow; (c) keeps the trap.
- **What goes.** The `worktree.land` and `worktree.bootstrap` targets, the `worktree.base` per-worktree config and the root-must-be-on-a-branch check in `worktree.new`
  (all existed only to tell `worktree.land` where to commit). `worktree.new` is unchanged otherwise (T-0216: fetch, branch off `origin/main`).
- **How work lands.** Push `agent/<slug>`, merge a GitHub PR, remove the worktree by hand (`docs/HOW_TO_DEVELOP.md` step 6, `AGENTS.md`).
- **Rollback.** Revert the change; `git log -S'worktree.land' -- Makefile` has the old target. Worktrees made meanwhile carry no `worktree.base`, so recreate them if `worktree.land` returns.

Reason: operator decision (2026-11-29), task T-0224; closes the L66 'Diverged root' debt item.

## L68 — cf-tg: the operator chats with the watcher from Telegram, free text only (extends L64)

The operator wants to answer from the phone in plain words and have the watcher agent act on it, as in the shift thread of L64. Operator decisions
(2026-11-29, idea `2026-11-06-telegram-two-way-bot`, task T-0223): no buttons and no command syntax; the agent reads the text and acts within section 3 of the
watcher skill (`cf answer` etc.), so task state keeps its one writer.

- **Runtime.** A T3 workflow `cf-tg@1` (`t3/workflows/cf-tg.ts`) on `every("1 minute")`. A tick is one step, `cycle`, of at most 50 s: a long poll of `getUpdates`
  (`timeout` = the seconds left of the 50, so the first poll of a tick asks for 50) in a loop, and every 4 s while it waits a pass over the queue. **Probed 2026-11-29 on a throwaway
  second T3 server (own `--base-dir`, T3 0.1.12; the live factory untouched, server stopped after):** a step that blocks 75 s inside `every("1 minute")` does
  not stall the trigger: the next tick started at +60 s while the first was still running, and the first ended `completed` after 75 s, so a step may block for
  many seconds (no step timeout hit) **but ticks do overlap when a step outlasts the interval.** So the cycle is bounded, not just short: it polls for 50 s at most
  (`CYCLE_MS`), every call it makes has a timeout of 8 s (`CALL_MS`: the Telegram port's call timeout, and `timeoutMs` of the t3 CLI port built in `cf-tg.ts`; a long poll's HTTP
  timeout is its seconds and 4 s), and it starts no call that could end after 56 s (`HARD_MS`; typing needs time for the calls after it, a delivery for two): late in a cycle it only
  polls, and the work waits for the next tick. A cycle that cannot be bounded for lack of a reply still ends at the timeouts, never past ~56 s. And because overlap is T3's, not ours, the
  cycle holds a store lease `cf/tg/lease` = `{holder, until}` (62 s, taken with `update`, given back at the end): a cycle that finds another's live lease does nothing and its tick ends
  `stopped`, so two cycles never write `cf/tg/state` or poll one token (a second `getUpdates` consumer gets 409) at once. A crashed cycle's lease runs out by itself and costs one tick.
  Not probed: that `store.entry.update` is atomic on T3 (the bounds make a real overlap rare; the lease is the second line). No separate daemon.
- **Who is heard.** Only a message whose `chat.id` is `chatId` and whose `from.id` is `telegramOperatorId` (alerts.json). Anything else (another chat or user, an edit, a message without text)
  is dropped and logged with the update id and the reason, never its text; its update is still confirmed. Keys: `telegramChatTokenFile` (the bridge's own bot: one `getUpdates`
  consumer per token; L71 lets it be cf-watch's `telegramTokenFile`, which only sends), `chatId` (shared with cf-watch), `telegramOperatorId` (no default). With any of
  the three unset the tick ends `skipped` naming the key (T-0229: skipped runs stay out of `t3 workflow list`; a `stopped` tick every minute flooded it) and calls neither Telegram nor T3, and `cf-watch` alerts once per distinct set of missing keys
  (`chat-bridge` ledger key; there is no `doctor` command, this alert is the report). A tick whose cycle ran and accepted, dropped, sent and replied to nothing also ends `skipped`, with the
  summary as its reason (T-0103: 1440 completed runs a day for nothing); a tick that did any of them ends `completed` with its summary, and a failed poll still ends `stopped`. The token file must be mode 0600: the adapter refuses another mode before
  any request, and reads the file at every call.
- **State.** One store entry, `cf/tg/state` = `{offset, queue}`, written only by the cycle. A batch of updates is queued and the offset moved past it in one write, so a
  restart neither replays nor loses a message (Telegram re-sends an update it was not confirmed; one below the offset or already queued is ignored). The queue holds the
  message text until it is answered (the T3 store is local, like the thread it goes to).
- **Delivery.** The head of the queue only, one message at a time, in order. The target is the shift's thread, `cf/watcher/thread/<shift>/<date>`, of the shift open now
  (whoever holds it); with no open shift, the shift `day` of today (the first shift of `watcher.json` when none is named `day`). No thread, or one the server no longer knows:
  `t3 thread start` with the watcher brief (the message waits for that first turn); busy or unreadable: wait; idle: `t3 thread send "[telegram] <text>"`. The `[telegram] ` mark is what
  the watcher skill keys its concise-reply rule on. A message that could not be delivered in 30 min is answered with an error line.
- **Reply.** After the send the cycle watches the thread: the turn that answers the message is found in the thread, not from a run id read before the send (T-0226): `t3 thread show --messages 100` lists
  every message with its `role` and `runId`, and a user message shares its `runId` with the assistant's reply (probed 2026-11-29 on T3 0.1.12, fixtures `thread-show-turns.json`, `thread-send.json`). The turn
  is the one of the first user message whose text is the sent `[telegram] <text>` after the messages of the thread's latest run seen just before the send (that run id only bounds the search, so an earlier
  identical message is not taken); a wake turn that started between that look and the send has other text and is skipped. `t3 thread send --json` prints the run it started on an idle thread, but what it prints for a busy thread
  was not observed, so cf-tg does not use it. When that turn is over (the thread is idle and it is the latest run, or a later turn has written messages), its last assistant text is the reply (T3 gives no per-run status: `failed`/`interrupted` is read from the thread only while the operator's turn is still its latest run, so an interrupted turn that left partial assistant text and was followed by a wake turn is mirrored as its answer; and more than 100 messages after the operator's message push it out of the window, which ends as `did not answer in time`, never as another turn's text); a `failed`/`interrupted` turn or one with no assistant text
  gives the line `The watcher's turn failed; see its thread.`; 30 min without an end gives `... did not answer in time ...`; a vanished thread gives its own line. Every accepted message gets
  exactly one answer, sent as a reply to it, plain text, cut to 4096 characters, no dependence on the agent remembering a send step. A refused send is retried on the next pass, at most
  5 times, then given up and logged.
- **Typing.** `sendChatAction("typing")` right after a message is accepted and again every 4 s while any message waits (queued, behind a busy turn, or in its turn), until its reply is sent.
  Between two ticks (the cycle ends a few seconds before the next starts) the indicator can lapse for a moment.
- **Shift log.** Every accepted message, send, turn end and reply is an entry `{at, item, action, outcome, source: "telegram"}` with ids, thread and outcome and a digest of the text, never the text, at
  `cf/watcher/log/<shift>/<date>/telegram`, written only by cf-tg (the watcher agent rewrites its own array `cf/watcher/log/<shift>/<date>` by read-append-write, so a second writer there would lose entries).
- **Known gaps (accepted, filed as debt).** cf-tg also starts the thread when none exists (L69 puts that start and the key write under one lease shared with cf-watcher, so the second writer no longer races the first);
  a crash between a send to the thread or to Telegram and the write of the state after it repeats that one send.
- **Not chosen.** Inline buttons or commands (operator: free text only); a separate long-poll process (needs operator approval; the probe shows a step may block); one `getUpdates` per tick with a 4 s stall in typing
  (the cycle polls again with the time left); a webhook (no inbound port, L10).
- **Rollback.** Delete `t3/workflows/cf-tg.ts` from the deploy (`make t3.deploy` removes deployed files the tree lacks); `cf/tg/state` and `cf/watcher/log/*/*/telegram` are read by nobody else. The new alerts.json keys are ignored by every other workflow.

Reason: operator decision (2026-11-29), task T-0223; builds on the one-thread-per-shift model of L64 and the Telegram alerts of L59 (`cf-watch`).

## L69 — One leased start of the shift's thread, shared by cf-watcher and cf-tg (amends L64, L68)

The key `cf/watcher/thread/<shift>/<date>` had one writer (L64); L68 gave it a second, because a message can arrive with no open cron shift, where cf-watcher starts
nothing. Both read the key, ran `t3 thread start` and wrote the key in separate runs, so a tick and a first message of the shift that saw no thread in the same few
seconds started two threads for one shift, and the later write won (the other thread stayed running, unreferenced). Debt item T-0227.

- **Options.** (a) One function both workflows call under a store lease [chosen: smallest change, no new workflow, the lease pattern of L68's `cf/tg/lease`]. (b) cf-tg asks cf-watcher to
  start (`t3 workflow start cf-watcher`) [not chosen: cf-watcher acts only on a cron-held shift, so it cannot serve a message outside one, and two cf-watcher runs would still race].
- **Rule.** `startShiftThread` (`lib/watcher-thread.ts`) is the only code that calls `t3 thread start` for a shift's watcher thread and the only code that writes the key. It takes the
  lease `cf/watcher/thread-lease/<shift>/<date>` = `{holder, until}` (`update`, pure `leaseAfter` in `lib/policy.ts`, `THREAD_LEASE_MS` = 150 s, longer than the t3 CLI port's 2 min
  timeout; given back at the end, runs out by itself after a crash), then re-reads the key: an id other than the one the caller saw means another run started a thread (`already-started`,
  nothing starts); else it starts the thread, writes the key and gives the lease back. A failed start writes no key.
- **Callers.** cf-watcher's `thread` step (holder `cf-watcher`): a `must-start` outcome of `tendShiftThread` goes through `startShiftThread`; a held lease ends the tick `stopped` (the next tick, 20 min later,
  wakes the thread), `already-started` ends it `completed` with no wake. cf-tg's delivery (holder `cf-tg`): a held lease or `already-started` leaves the message queued, and the next pass (4 s) finds the thread and
  waits for its first turn like any busy thread. A holder asking again takes its own lease back, so a replayed step is not locked out by its first try.
- **ASSUMPTION (unprobed, as in L68).** `store.entry.update` is atomic on T3, so two runs cannot both be handed the lease. The lease and the re-read under it narrow the window to that;
  if `update` is not atomic the old race remains, now one store write wide instead of one `thread start` wide.
- **Rollback.** Revert the change: cf-watcher and cf-tg go back to starting the thread on their own. The lease keys `cf/watcher/thread-lease/*` are read by nobody else.

Reason: tech debt T-0227 (2026-11-29); builds on L64 (one thread per shift) and L68 (cf-tg).

## L71 — cf-tg may poll the alert bot, and takes a read-only root token file (amends L68)

L68 gave the bridge its own bot and refused any token file other users can read. On instance `radar` the operator wants to chat with the bot that
already sends the alerts, whose token is the Docker secret `/run/secrets/telegram_token` (root, 0444), which the 0600 check refuses.

- **One bot per instance.** The bridge may use cf-watch's token: cf-watch only calls `sendMessage`, so the bridge is still the token's one `getUpdates` consumer.
  What must hold is one poller per token: a second instance needs its own bot (and its own chat, or both bridges hear every message).
- **Token file.** `tokenFileRefusal` (`lib/ports/telegram.ts`) passes a file no group or other can read (0600, as before) or a root-owned file no one can write
  (a Docker secret). Every process in the factory container runs as the one uid `factory`, so 0600 would hide the token from no process that 0444 shows it to;
  the check still refuses a file another uid could write or a group-readable file of a user.
- **Options.** (a) Accept a read-only root file [chosen: one rule, no infra change]. (b) Compose long-syntax secret with `mode`/`uid` [not chosen: unverified for
  `environment:` secrets outside swarm]. (c) Entrypoint copies the secret to a 0600 file [not chosen: a second copy of the token].
- **Rollback.** Revert the change; point `telegramChatTokenFile` at a 0600 file of the bridge's own bot.

Reason: operator decision (2026-11-30), use the radar alert bot for the watcher chat.

## L72 — Only cf@8 is registered: cf@6 and cf@7 are deleted (amends L61, L62)

L61 said "cf@6 keeps its steps" and L62 kept cf@6 and cf@7 registered, with the two-step merge and the `yolo-merge-state-<k>` reader, until `cf ls --all` showed
no unfinished run of them. On 2026-11-30 `t3 workflow list` showed no cf@6 or cf@7 run running, waiting or paused; their stopped runs cannot be resumed.

- **Options.** (a) Delete cf@6 and cf@7 now, the operator having checked that none is running, waiting or paused [chosen: one pipeline body, no dead branches]. (b) Keep
  them registered until `cf ls --all` shows no run at all, stopped ones included [not chosen: stopped runs cannot be resumed, so they are no reason to keep a body].
  (c) Keep the registrations and delete only the branches [not chosen: a registered version needs its body, so the branches would stay].
- **Decision.** `cf.ts` registers `cf` only as version 8 (and `cf-debt`). `lib/pipeline.ts` has no `version` switch for the merge or the runtime check: the merge is
  always the one step `yolo-merge-<k>` (`GitHubPort.mergeInOneStep`), and the runtime path is decided by the repo config alone (`runtime.enabled`, as in cf@8 before);
  a repo without a Compose stack runs without it. cf@8's step names, kinds, order and result types are unchanged: `t3/tests/snapshots/cf@8.steps.json` is the same
  file, the snapshots of cf@6 and cf@7 are deleted.
- **Deleted.** `GitHubPort.merge` and `MergeSteps` (and the fake's), `policy.mergeOutcome` (the state-JSON reader), `policy.journaledMergeOutcome`,
  `hasOneStepMerge`, `hasRuntimeCheck`, the cf@6 payload schema, and the tests that covered only cf@6 or cf@7. `mergeOutcomeOf` and `mergeVerdictText` stay: cf@8 uses them.
  The `version` the pipeline gets (8) only names the workflow in the PR text.
- **Supersedes** L61's "cf@6 keeps its steps" and L62's "cf@6 and cf@7 are unchanged" (and its rollback to cf@7); the rest of both stands. Debt item
  `2026-11-27-yolo-merge-state-step-redundant.md` is resolved by it.
- **Rollback.** Revert the change: cf@6 and cf@7 are registered again on the next `make t3.deploy`. A run of a deleted version cannot be resumed, so check `cf ls --all` for
  unfinished cf@6 or cf@7 runs before deploying this change.

Reason: operator decision (2026-11-30), one pipeline body with the runtime check always on its code path.

## L73 — An ended debt run that left its item in `active/` is reported, never restarted (amends L65)

`cf-debt` starts each item once (run key `cf/<repo>/debt/<path>/`), so an item whose run stopped, was cancelled, failed or was closed at the spec gate stays in
`active/` forever: `make debt.list` and the watcher read it as live debt while the feeder skips it silently (2026-11-30: all four code-factory items).

- **Options.** (A) `cf-debt` reports such items in its run result and the watcher lists them in the shift report [chosen: no repo write, no new `onEnd` side effect]. (B) `onEnd` adds a
  `Last run: T-NNNN <status>` line through a docs PR [not chosen: a second writer of repo docs, git/PR side effects in a replay-sensitive hook]. (C) `cf-debt` restarts a stopped item up to N times [not chosen: re-spends on work a human or reviewer stopped].
- **Stalled.** An item listed under `debt.dir` at `origin/<base>` whose run key exists and whose run is not live (`isLiveStatus`): ended `stopped`, `cancelled`, `failed`, or `completed` with the file left in place.
  A file moved to `resolved/` is no longer listed, so it drops out of the report.
- **Report.** Each pass the `feed` step result of `cf-debt` has `started: <repo>: <path>` and `stalled: <repo>: <path> <T-NNNN|no task id> <status>` lines, and a stalled item is logged as a warning;
  a pass with only stalled items is not `skipped`. Stalled items never count against `debt.maxQueued` (only live runs do) and are never started again. No alert (a separate task if wanted).
- **Watcher.** `.ai_skills/watcher` reads the latest `cf-debt` result; an item that is only stalled does not make a repo "fed" (L65 feeder rule), and each one goes under `forTheHuman` in the shift report.
- **Re-feed.** A human files a fresh item, or lets a run start again by changing the item's file name (the key follows the path).
- **Where.** `lib/debt.ts` `debtStalled` / `debtReportLines` (pure, table tests in `t3/tests/debt.test.ts`); `cf.ts` only wires them.
- **Rollback.** Revert the change and this entry; `cf-debt` goes back to skipping ended items silently. No store or repo state to clean.

Reason: operator decision (2026-11-30), task T-0237.

## L74 — The watcher feeds the repos with `debt.enabled: true`, not a named list (amends L65)

L65 and the watcher skill named `code-factory` and `enji-guard-radar`. On 2026-11-30 the operator stopped radar (`debt.enabled: false`) and created an instance
for another project; the skill still told every watcher to feed radar and had no rule for the new repo.

- **Feeder set.** Every `~/.t3/workflows/config/repos/*.json` of the instance whose `debt.enabled` is true, read on each pass; its `project` is the repo path.
  `debt.enabled` is the operator's opt-in: a repo with it false (or without a config) is not fed, ideas included. Radar's ready ideas are no longer fed while it is false.
- **Unchanged from L65.** Empty repo, ready idea first then debt, the once-only `cf/watcher/fed/<repo>/<idea file>` key, one fed task per pass across all repos, no invented features.
- **Where.** The skill alone (`.ai_skills/watcher/SKILL.md` sections 1 and 2), as for L65: the set is a directory read and a field check; no code in `lib/policy.ts`.
- **Not chosen.** A repo list in `watcher.json` (a second place to keep in step with the repo configs).
- **Rollback.** Revert this entry and the skill edit; the skill goes back to the two named repos. Fed keys stay as they are.

Reason: operator decision (2026-11-30), task T-0247.

## L75 — cf@9: a run frees its slot while it waits on a person at the spec gate, the plan gate or a failed-step ask (amends L59)

Until now a run gave its running slot back only at the human PR review gate (`slot-release-0`, counted as reviewing against `wipReviewCap`). At the spec gate
(up to 7 days), the plan gate (7 days) and the retry/stop ask after a failed agent step (3 days) it kept the slot, so a slot of `maxRunning` sat idle while a human was away
and the repo's other tasks waited for it.

- **Options.** (a) Free the slot at those three asks, switchable per repo, freeing by default [chosen: the idle slot is the problem; a repo can still keep today's behaviour]. (b) Free it always, no switch [not
  chosen: no way back for a repo whose people answer within minutes and whose slot is scarce for another reason]. (c) Count these runs as reviewing too [not chosen: they are not in review; the cap
  would then block new tasks for runs that have no PR].
- **Decision.** New repo config field `holdSlotWhenBlocked: boolean`, default `false` (a config without it is `false`). cf@9 with it `false` releases the run's running slot in a step right
  before each of those asks (`slot-release-spec-<k>`, `slot-release-plan-<k>`, `slot-release-failed-<step>`) and, when the answer lets the run go on (`approve`, `revise`, `retry`), takes
  a slot again (`slot-<ask>-<k>-<i>`, waits on `cf-slot` like a start slot) with no review cap check, as the `h<k>` re-acquire after the review gate does. On `close`, `stop` or no
  answer the run takes none. The run is never marked reviewing. With `true` cf@9 keeps the slot through the asks and has the steps of cf@8. A usage-limit failure asks nobody and keeps the slot.
- **Pure decision.** `policy.releasesSlotAtAsk({ version, holdSlotWhenBlocked, ask })`, table-tested; cf@8 never frees (its steps cannot change while runs of it are live).
- **Amends** the slot rules of the review gate only by adding asks: the review gate itself (`slot-release-0`, reviewing, `h<k>` re-acquire, the cap) is unchanged. `onEnd` still frees whatever slot the run holds; it is idempotent, so a run that ends while waiting at an ask (holding none) is fine.
- **Cost.** After the answer a run may wait for a slot (up to the ten-minute re-check or a `cf-slot` signal) with its worktree and agent thread idle; a repo at `maxRunning` can thus have more
  started-but-waiting runs than slots. That is the point of the change; set `holdSlotWhenBlocked: true` to keep a run's place.
- **Versions.** cf@8 stays registered, with its snapshot untouched, until `cf ls --all` shows none of its runs unfinished; `cf add` and `cf-debt` start cf@9. One body in `lib/pipeline.ts`, switched on `version`
  (as cf@6 to cf@8 were); `t3/tests/step-names.test.ts` pins both versions.
- **Rollback.** Set `holdSlotWhenBlocked: true` in a repo's config for cf@8's behaviour on new runs (runs in flight keep the payload they started with), or revert this change and register only cf@8 again
  once no cf@9 run is unfinished (a run of a deleted version cannot be resumed; check `cf ls --all`).

Reason: operator decision (2026-12-01), task T-0250.

## L76 — A run that ends ends its agent threads through T3's MCP endpoint (amends L59)

Report (another instance, T-0102): after the run was `stopped`, its implementer kept running `make verify` on the shared test stack for about 40 minutes and
overwrote the gate log. There is no `cf stop`; a run stops through `e.stop` in the body, mostly after a failed agent step.

- **Evidence (T3 0.1.12, a throwaway second server, 2026-12-01, haiku and sonnet probe agents).** An `agent.try` that hits its `timeout` sets the thread `interrupted` and kills its
  foreground and `run_in_background` Bash children; a `setsid nohup` child survives (reparented to init). `t3 workflow cancel` does the same to an in-flight agent step. A body `stop` after
  the agent step has ended does nothing to the thread: a thread whose agent started a background task stays `waiting`, and when the task exits it starts a new turn on its own (observed:
  the stopped run's thread wrote a new reply). That is the T-0102 mechanism. The `T3` globals of a workflow (`Object.keys(T3)`) and the `t3 thread` CLI (list, start, send, show) have no
  interrupt; continuing the thread with a short-timeout `agent` turn ends only the new turn and leaves the background task running.
- **Probe of the route.** The server answers `/mcp` locally (401 without a token; origin in `~/.t3/userdata/server-runtime.json`). No credential for it exists under `~/.t3/secrets`.
  `t3_thread_interrupt` without `stop` on a `waiting` thread answers `no_active_run` and changes nothing; with `stop: true` it answers `interrupt_requested`, the background child dies and the
  thread leaves `waiting` (T3 then reports `completed`, not `interrupted`). `make contract.live SCENES=threads` repeats this on a throwaway server.
- **Options.** (A) Report only: this entry, a prompt rule, a debt item [not chosen: the probe passed, the leak stays]. (B) Persist thread ids in the store from the body [not chosen: new steps,
  hence a new body version]. (C) `onEnd` ends the threads of the run's own agent steps through the MCP endpoint, reading the thread ids from the run's journal [chosen].
- **Decision.** `onEnd`, right after the slot is released and before the runtime stack and the worktree go, reads `t3 workflow show <run>` (steps of kind `agent` with a `threadId`), reads each
  thread's state (`t3 thread show`), and ends every thread in a turn (`running`, `waiting`, `starting`, `queued`, `preparing`) with `t3_thread_interrupt` `{ stop: true }`. Idle threads are left alone,
  so a second `onEnd` (T3 retries it) does nothing. Every failure (journal unreadable, state unreadable, interrupt refused) is a log line; `onEnd` never fails on it and the rest of the cleanup runs.
  No step, no step name and no store key is added, so cf@8 and cf@9 get the same `onEnd` and their step snapshots are unchanged.
- **Token.** T3's own MCP OAuth flow, run headless by the port (register, a pairing code from `t3 auth pairing create`, decision `full-access`, PKCE token), as the removed v1 runner did (L29).
  The token is kept in `~/.t3/secrets/cf-mcp-token.json`, mode 600, read and written only inside `lib/ports/t3mcp.ts`, never logged, replaced three days before it ends or when T3 refuses it.
  Old OAuth clients and sessions are not revoked (one per month).
- **Where.** Pure `policy.agentThreadIds`, `isThreadWorking`, `threadsToEnd` (table tests in `t3/tests/policy.test.ts`); `lib/run-threads.ts` composes the t3 CLI port and the new
  `lib/ports/t3mcp.ts` (tests: `run-threads.test.ts`, `t3mcp.test.ts` against a local server that answers like T3, `pipeline-threads.test.ts` for the end hook of a stopped, completed and
  cancelled run on both versions); `cf.ts` only wires them. The `t3cli` port's `T3Step` now carries `threadId`.
- **Not fixed.** A process the agent detached with `setsid`/`nohup` survives (probe above); `prompts/rules.md` forbids it and `docs/tech_debt/active/2026-12-01-detached-agent-process-survives-thread-end.md`
  records it. cf never kills a pid.
- **Rollback.** Remove the `d.threads.end` call in `onEnd` (and the `threads` dep); nothing else to clean. Delete `~/.t3/secrets/cf-mcp-token.json` and, if wanted, the `code-factory-*`
  sessions in `t3 auth session list`.

Reason: operator decision (2026-12-01), task T-0251.

## L77 — cf ships a `pr-walkthrough` skill to every repo it serves

Need: a reviewer of a big cf PR (miracare_monorepo #264, #267) gets a diff and a PR body that says "verify ✅" with no
artifact behind it. A one-page orientation (context, before/after, proofs with a readiness verdict, file tree, steps)
cut the time to understand those PRs; the procedure is not specific to one repo.

- **Options.** (a) The skill lives in cf `.ai_skills/pr-walkthrough/` and `make t3.deploy` installs it at
  `~/.t3/workflows/skills/pr-walkthrough/` [chosen: one copy, every served repo, no repo change except one gitignore line].
  (b) Each repo carries its own copy [not chosen: copies drift; it began this way in miracare_monorepo #270].
  (c) A pipeline step that builds the page for every big PR [deferred: changes the run body, so it needs cf@10 while 9
  cf@9 runs are live; a follow-up decision once the page format settles; promoted by L83].
- **Decision.** (a). `make t3.deploy` also links it into `~/.claude/skills/`, the personal skill dir Claude Code
  loads in every repo, so an agent finds it without being told the path; other agent CLIs get the path by hand.
  Agents run it on request: `python3 ~/.t3/workflows/skills/pr-walkthrough/scripts/render.py`. `serve.sh` binds
  127.0.0.1 by default: the pages show private code and the server has no auth.
  Output goes to the repo's main checkout `.pr-walkthroughs/` (gitignored by the repo), shared by its worktrees; UI
  language per machine in `.pr-walkthroughs/config.json`, default `en`. No workflow, policy or step changes.
- **Tests.** `tests/test_pr_walkthrough.py` (verdict, diff stats, validation errors by name, render in two languages, CLI exit codes).
- **Rollback.** Revert the change, `rm -rf ~/.t3/workflows/skills/pr-walkthrough` and
  `rm ~/.claude/skills/pr-walkthrough`; nothing else reads it.

Reason: operator decision (2026-12-02).

## L78 — `debt.maxQueued` does not count fed runs waiting at the PR review gate (amends L65)

Live on 2026-12-01: miracare_monorepo had `maxRunning` 3, `debt.maxQueued` 3 and three debt runs at the PR review gate. `debtRunState` counted them as queued, every cf-debt pass reported
"nothing to feed" and 0 of 3 slots were busy for hours. A run at review holds no running slot (`slot-release-0`) and is listed in `cf/slots/<repo>/reviewing`; `wipReviewCap`
(`policy.isReviewCapReached` at the start slot) already bounds unreviewed PRs, so `maxQueued` was a second, tighter bound on the same thing.

- **Options.** (A) Exclude runs at the PR review gate [chosen]. (B) Exclude every human wait, spec and plan gates and failed-step asks too [not chosen: specs waiting for the human would be
  unbounded]. (C) Leave as is and raise `maxQueued` [not chosen: the limit stays unclear, it would mean "in work plus waiting for review" under another number].
- **Decision.** `debt.maxQueued` is the number of fed debt runs in work: live runs with a `cf/<repo>/debt/` key that are not in `cf/slots/<repo>/reviewing`. A run at a spec gate, a plan
  gate or a failed-step ask still counts. An ended run does not count. `wipReviewCap` stays the only bound on PRs waiting for review. `startedKeys` is unchanged: a started item is never restarted.
- **Where.** cf-debt reads `cf/slots/<repo>/reviewing` (the store key `pipeline.ts` writes) inside its `feed` step and passes the ids to `debtFeedPass`/`debtRunState` (pure, `lib/debt.ts`,
  table tests in `t3/tests/debt.test.ts`). Each repo's pass logs `debt feed: <repo>: queued <n> (review <m> not counted), maxQueued <k>`. A failed read of the key logs `debt feed skipped: <repo>: reading cf/slots/<repo>/reviewing failed: ...` and skips that repo's pass, like a failed fetch. No step name, store key or cf version changes.
- **Rollback.** Revert the commit; the store key is only read.

Reason: operator decision (2026-12-01), task T-0121.

## L79 — Container scratch lives off the writable layer: `/tmp` on tmpfs, caches and run worktrees on volumes

A `make factory.up` that recreated the container took many minutes: containerd deletes the old writable layer file by file,
and that layer held about 7000 temp dirs in `/tmp` (`cf-git-contract-*`, `cf-t3cli-*`, `cf-shell-*`, left by test runs that
were killed before their `after` cleanup) plus the uv and pnpm caches, on a 5400-rpm disk. Every recreate (image, secret or
config change, L27) paid it.

- **What.** `compose.yaml` mounts `/tmp` as tmpfs (`exec,mode=1777,size=2g`; tests run binaries there), and named volumes
  `uv-cache` on `~/.cache/uv`, `pnpm-cache` on `~/.cache/pnpm`, `run-tmp` on `/home/factory/cf-tmp`. The pnpm store is already on
  `/factory` (volume). `~/.cache/node` (corepack's pinned pnpm, image content) stays in the image: a volume would freeze an old copy.
- **Run worktrees.** The pipeline's live and red worktrees (`cf-live-*`, `cf-red-*`, full checkouts) go to `CF_RUN_TMP`
  (`/home/factory/cf-tmp`) through `HostPort.tempDir()`, which falls back to the OS temp dir when unset (tests, the host).
  On tmpfs they would cost RAM and vanish on a restart mid-run; on the volume they survive a recreate as they survived a restart before.
- **Trade-off.** `/tmp` is now RAM-backed (13 GiB host, swap on the same HDD) and emptied on every restart; nothing in it must survive one.
  A run that fills 2 GiB of `/tmp` gets ENOSPC instead of filling the disk.
- **Not chosen.** `/tmp` as a named volume (recreate fast, but leftovers pile up forever and need a cleanup step); `TMPDIR` pointed at a volume
  (moves the same leftovers into it); moving `/var/lib/docker` to an SSD (host change, not in the repo; still worth doing).
- **Stryker cache (2026-12-03).** `stryker-cache` on `~/.cache/code-factory` keeps the shared Stryker incremental file
  (Makefile `STRYKER_CACHE`): on the layer, every recreate made the next `make verify` a full ~6,700-mutant pass.
- **Rollback.** Revert the commit and `make factory.up`; then `docker volume rm` the `run-tmp`, `pnpm-cache`, `uv-cache` and `stryker-cache` volumes of each instance.

Reason: operator decision (2026-11-29) after a slow recreate of `factory-radar`.

## L80 — The factory container serves every repo's PR walkthrough pages from its start (amends L77)

Need: the operator wants a walkthrough for every miracare_monorepo PR and could not open one: `serve.sh` ran by hand inside
the container on `127.0.0.1:8765`, which no host port reached, and it dies with every restart.

- **What.** `infra/factory/walkthrough_server.py`, installed as `factory-walkthroughs`, serves only
  `/factory/repos/<repo>/.pr-walkthroughs/*.html` (URL `/<repo>/<n>.html`, `/` lists them) on container port 8765, bound to
  `0.0.0.0` inside the container. Names are matched by pattern and a page that resolves out of its dir is refused, so no other
  repo file (`.env`, code) is reachable. The entrypoint starts it in the background; a failure never fails the start.
- **Ports.** `compose.yaml` publishes `127.0.0.1:7765:8765`; an instance publishes `127.0.0.1:${INSTANCE_WALKTHROUGH_PORT}:8765`,
  a required `.env` value like `INSTANCE_T3_PORT`, so two instances never clash. An older instance `.env` fails `make factory.up`
  with a message naming the variable until the line is added.
- **Not chosen.** One fixed host port for all instances (the second instance fails `up`); an optional variable defaulting to 7765
  (same clash, silently); serving `/factory/repos` with `http.server` (exposes every repo file); starting it by hand as L77 had it
  (dies on restart, and the operator could not reach it).
- **Still on request.** For a PR cf opened, L83 (cf@10) makes the page itself when the run reaches the human review gate. Agents still
  run the skill on request (L77) for any other PR, and for a PR of a cf@8 or cf@9 run; the watcher makes a page by hand only for those.
- **Tests.** `tests/test_infra_walkthrough_server.py` (URL mapping, refused paths, index, live server), `tests/test_infra_entrypoint_walkthroughs.py`,
  `tests/test_infra_instances.py` (published ports per instance).
- **Rollback.** Revert the commit and recreate the container (`make factory.down` + `make factory.up`); the extra `.env` line is then unused.

Reason: operator decision (2026-12-03), in the day watcher shift.

## L81 — `cf-pr-sync`: a PR merged or closed on GitHub ends the run's review wait within minutes (amends L51, L75)

Live on 2026-12-03: 7 PRs were merged on GitHub and their runs stayed at `human-<k>` for up to 2 h, because the gate asks with `timeout: "2 hours"` and only then runs
`pr-poll-<k>`. Each run kept its entry in `cf/slots/<repo>/reviewing`, so `wipReviewCap` blocked new tasks until the watcher withdrew the questions by hand
(`t3 workflow withdraw`).

- **Options.** (A) A new trigger workflow `cf-pr-sync` that withdraws the question of a PR already merged or closed [chosen]. (B) A shorter gate timeout [not chosen: needs cf@10 (the
  `human-<k>` ask is a live version's step) and every poll adds journal rows to each of up to 400 rounds]. (C) The watcher pass [not chosen: at most every 20 min and only while a shift
  runs, so nights and off-shift hours are uncovered]. (D) A GitHub webhook [not chosen: needs a public endpoint; the factory has none].
- **Decision.** `cf-pr-sync@1` (`t3/workflows/cf-pr-sync.ts`) runs every 5 min. One `sync` step lists the open questions (`t3 workflow questions`), keeps `human-<k>` asks with a
  "Pull request" link that belong to live runs of workflow `cf` (repo from the run's tags, checkout from `config/repos/<repo>.json` `project`), reads each PR with the same GitHub port the gate
  uses (`readPr`), and withdraws the question only when GitHub says `merged` or `closed` (`t3 workflow withdraw --run <id> --wait human-<k>`). The run then takes the ask as timed out, polls at
  once and ends through its existing `merged on GitHub` / `PR closed on GitHub` path. `open`, a read failure, a PR not found and a repo with no `project` leave the question alone; a failed
  withdraw is reported and retried on the next tick. cf@8 and cf@9 bodies and step names do not change, so no version bump.
- **Bounds.** At most `prSyncMaxReads` PR reads a tick (alerts.json, default 20); the rest are logged as `deferred`, and the window moves every minute so no question starves.
  The interval is `prSyncEvery` (default `5 minutes`), read when the file loads: a change applies after the next deploy or T3 restart that reloads `cf-pr-sync.ts`. A malformed value takes its default and is named in the tick's result.
- **Paused or held repos are still synced.** The tick only ends waits; it starts nothing and the pause and the hold gate only new work.
- **ASSUMPTION (checked 2026-12-03).** T3 0.1.12's workflow API has no in-workflow withdraw (only `cancel`), so the withdraw is `T3CliPort.withdrawQuestion`, the one place TS spawns `t3`,
  not an engine-port call. `t3 workflow withdraw --help` lists `--run`, `--wait`, `--reason`, `--json`; an unknown run answers `Workflow run <id> was not found.`.
- **Logs.** One line per branch: `withdrawn`, `skipped open`, `read failed`, `withdraw failed`, `deferred`. A tick with nothing but open PRs ends `skipped`, so the run list does not fill up.
- **Tests.** `t3/tests/pr-sync.test.ts` (policy tables, the tick on the fake engine, and a cf@9 run at `human-1` ended by one tick); the CLI call in `t3cli.test.ts` and the t3cli contract.
- **Rollback.** Delete `~/.t3/workflows/cf-pr-sync.ts` (a later `make t3.deploy` of an older tree removes it too); runs fall back to the 2 h poll. Nothing in the journal or the store
  needs cleaning: a withdrawn question is an ordinary timed-out ask. Deploy with `make t3.deploy` while no long step runs.

Reason: operator task T-0102 (2026-12-03).

## L82 — `cf merge-batch`: merge many PRs with `[skip ci]`, dispatch the deploy once per chunk (amends L54, L59, L81)

Need (operator, 2026-12-04): in miracare_monorepo every push to `main` builds and deploys (side-backend, storefront, saleor workflows), so N cf PRs merged one by one are N
deploys. The operator wants to merge a batch and deploy once. The single-PR path (`yolo-merge-<k>`, L54, L62; a person's `merge` answer) is not changed.

- **The caveat.** GitHub evaluates a workflow's `paths:` filter against the diff of the one push that triggers it. With a batch of squash merges, "all PRs but the last carry
  `[skip ci]`" deploys only what the *last* PR touched: PR 3 changes `side_backend/`, PR 10 only `storefront/`, and the side-backend deploy never runs; the same if the last PR is docs-only.
- **Options.** (a) Mark **every** PR of a chunk `[skip ci]`; after the last merge run `gh workflow run <file> --ref <base>` for each workflow whose `push` filters match the **union**
  of the chunk's changed files [chosen, operator's recommendation]. (b) Keep "the last PR deploys" and warn when the union of paths is not covered by the last PR's [not chosen: it
  knows the hole and leaves it open; the skipped PR is never deployed, and a docs-only last PR deploys nothing].
- **Where it runs.** A new workflow `cf-merge-batch@1` (`t3/workflows/cf-merge-batch.ts`, body `lib/merge-batch.ts` on the engine port, pure decisions `lib/merge-batch-plan.ts`);
  `cf merge-batch` only resolves the tasks and starts it (`t3 workflow start`, one run per batch, the key holds the minute). Why a workflow: the gates (checks wait, merge refusal), the
  deploy wait (up to an hour) and the live test need a journal that survives a restart, and the post-merge command, the hold and the git worktree are workflow steps already (L54). Not
  chosen: Python doing it with `gh` (no journal, would copy L54's live test and hold into the CLI); answering `merge` to each task's run (the run merges through `T3.pullRequests.act`, which
  carries no commit message; a batch needs one merge sequence, not N runs). Which PR a task has: the branch `policy.branchFor(id, title)`, the run's title gives the title.
- **Command.** `cf merge-batch <T-ids...> [--size N] [--dry-run]`. The tasks must belong to one repo; the order given is the merge order. The size is `--size`, else the repo config's
  `mergeBatch.size`, else 10 (an integer from 1); a longer list is cut into chunks of that size, each chunk one deploy unit that is merged, deployed and tested before the next starts.
  `--dry-run` starts the same run with `isDryRun`: it reads PRs, files and workflows and ends with the plan (chunks, the PRs, `[skip ci]` on every one, the `gh workflow run` lines, the live test);
  merges, dispatches and tests nothing; a refused plan ends `stopped` with the plan and the refusal, and the CLI exits 1.
- **Per PR (same gates as L54's YOLO path).** A draft is marked ready and settles 2 minutes; `waitForChecks` 30 minutes; `policy.checksVerdict` must say `merge` (passing or no checks):
  failing, pending, timed out, closed, or merged by someone else stop the batch. The merge is `gh pr merge <url> --squash --subject "<title> (#<n>)" --body "<PR description>\n\n[skip ci]"` for `mergeMethod: squash`, or `--merge --subject "Merge pull request #<n> from <owner>/<branch>" --body "<PR title>\n\n[skip ci]"` for `mergeMethod: merge` (GitHub's
  own subjects; the marker on a line of its own, the last line of the message, every PR of the chunk, the last one too). `rebase` writes no commit message of its own, so it is refused. A refusal is read as in L62 (`conflict` or `failed`, GitHub's text). The merge step first
  reads the PR, so a replay after a lost journal write finds it merged and goes on.
- **Plan, before any merge (it refuses, nothing is merged).** The repo is not held; `mergeMethod` is `squash` or `merge` (the marker lives in the squash or merge commit message); `runtime.enabled` is off (see Interaction);
  every task has an open PR on the base branch whose file list is known (GitHub lists at most 3000); the repo's `.github/workflows/*.yml` at `origin/<base>` are all readable; and every workflow
  that the chunk's push would start has a `workflow_dispatch` trigger. A workflow that starts on the push but cannot be dispatched would never run, so the plan refuses and names it; the operator
  adds the trigger or lists the file in `mergeBatch.ignoreWorkflows` (a pure CI file that needs no run; it is then not dispatched either).
- **Matching** (`merge-batch-plan.ts`): a hand-written reader of the `on:` block (block and flow lists, quoted values, comments; a file it cannot read is refused by name, never read as "no trigger"),
  GitHub's filter patterns (`*` stops at `/`, `**` does not, `?`/`+`/`[]`, `!` negation in order), `branches`, `branches-ignore`, `paths`, `paths-ignore`, tag-only pushes. It errs toward dispatching
  (`**/` may match nothing). The set is read again from `origin/<base>` after the chunk's last merge, from the files the merged PRs changed then (a PR may have got new commits since the plan).
- **Deploy.** Per workflow to dispatch: the existing runs are listed, `gh workflow run <file> --ref <base>`, then one poll a minute (`gh run list --event workflow_dispatch`) judges only the runs that were not there
  before (`deployState`); every one must complete with `success` within `mergeBatch.deployTimeoutMinutes` (default 60). No workflow to dispatch (a docs-only chunk) is not an error.
- **Live test.** After the chunk's deploy has finished, not after each skipped merge, the repo's `postMerge.command` runs once on a fresh worktree of `origin/<base>` (`postMerge.timeoutMinutes`), the L54 live test. No command: none.
- **A PR fails to merge mid-chunk (conflict, branch protection, red checks).** The batch stops, does not continue by itself, dispatches nothing and tests nothing. The stop reason (what `cf show` and cf-watch's STOP alert print) lists
  *merged and deployed in earlier chunks*, *merged in this chunk and NOT deployed*, and *not merged*, says plainly that the merged ones are not deployed, and gives the `gh workflow run` lines that would deploy them by hand. No hold:
  nothing is known to be broken. After the cause is fixed, `cf merge-batch` again with the PRs listed as not merged.
- **A deploy or the live test fails.** The chunk is merged; one failure after N merged PRs does not say which one broke it. So: **no PR is reverted** (L54 reverts the one PR it knows; reverting N would undo working PRs and deploy N times
  more), the repo is held (`cf/hold/<repo>` with the failure, the chunk's PRs and merge commits, `pr` = the chunk's last PR, `revertPr` null, the run id: new cf runs wait, `cf unhold` releases it, cf-watch alerts as for any hold),
  the batch stops (later chunks stay unmerged), and the stop reason says so. The operator finds the culprit and reverts it, or the whole chunk, by hand.
- **Interaction.** (1) The tasks' own runs sit at their review ask; after the merge `cf-pr-sync` (L81) ends the wait within 5 minutes and each run ends "merged on GitHub", with no post-merge check of its own unless `runtime.enabled` (L61), which would
  run one live check per run after each skipped merge, the thing this must not do: so a runtime repo is refused (debt item). (2) A YOLO repo works the same: its live test is `postMerge.command` and it runs once per chunk. (3) A repo on hold refuses the
  batch at the CLI and in the run. (4) No new cf version: `cf@8/9/10` bodies and steps are unchanged.
- **Prerequisite for (a), not in this change.** miracare_monorepo `storefront.yml` gates its `build` on `github.event_name == 'push'`, so a `workflow_dispatch` runs it and deploys nothing. Until that small monorepo PR lands, a batch with
  storefront changes would look deployed and not be. The plan cannot see a job-level condition in general; it flags the literal `github.event_name == 'push'` in a workflow it dispatches (`WARNING` in the plan and the run's log) and does not refuse.
  Side-backend and saleor deploy on dispatch already.
- **Not verified live.** No `gh pr merge --subject/--body`, `gh workflow run` or `[skip ci]` was run against GitHub (the operator forbade a live merge to prod main). Verified: the reads over gh 2.106.0 recordings
  (`change-view`, `change-files`, the latter shows a rename carries both paths), the write arguments against `gh <cmd> --help`, the whole run on the fake engine, GitHub and git. ASSUMPTIONS: GitHub honours `[skip ci]` in the body of a squash message and
  the push's `paths:` are tested against the squash commit alone; `gh run list --event workflow_dispatch --branch <ref>` lists the dispatched run within the deploy wait. First live use: one chunk of two PRs on `code-factory-smoke`.
- **Residuals.** The PR head is not pinned at the merge (`--match-head-commit` would need the head from the read; L54 has the same gap). A replay after a crash between a dispatch and its journal write dispatches that workflow twice (an extra deploy,
  not a missed one). A repo that requires PR branches to be up to date refuses the second merge of a chunk as `BEHIND` (a conflict): the batch stops there, it has no rebase round like L54's. `cf ls` lists only `cf` runs: follow a batch with `cf show <run>` or `t3 workflow list` (debt item `2026-12-04-cf-ls-does-not-list-merge-batch-runs.md`). The `on:` reader is a subset of YAML. Debt: `2026-12-04-merge-batch-refuses-runtime-repos.md`, `2026-12-04-merge-batch-not-verified-live.md`.
- **Rollback.** Delete `~/.t3/workflows/cf-merge-batch.ts` (and `make t3.deploy` of an older tree removes it): no batch can start. Nothing in the store needs cleaning except a hold the batch set (`cf unhold <repo>`). Merged PRs stay merged; revert them as PRs.
- **Tests.** `t3/tests/merge-batch-plan.test.ts` (tables), `t3/tests/merge-batch.test.ts` (scenarios on the fake engine: two chunks, order of merge/dispatch/deploy wait/live test, every stop, every refusal, the dry run, replays),
  `t3/tests/github-batch.test.ts` (the port over the recordings and the documented arguments), `tests/test_cfpkg_batch.py` and `tests/test_cfpkg_cli.py` (the CLI).

Reason: operator task (2026-12-04): one deploy per batch instead of one per PR, with the paths caveat decided (a).

## L83 — cf@10 builds a PR walkthrough page when a run reaches the human review gate (promotes L77 option (c); amends L77, L80)

Need: on 2026-12-04 none of the 10 open miracare_monorepo PRs (#286-#295) had a page: the L77 skill and the L80 page server exist, but a
page was made only when someone asked, and the night shift was not asked. A page is orientation for a person, so it is built where a person
is about to look.

- **Options (link URL).** (a) The container reads `CF_WALKTHROUGH_PORT`, the host port the page server is published on [chosen]: `compose.yaml` sets
  `7765`, the instance override sets `${INSTANCE_WALKTHROUGH_PORT}`, so a link is `http://localhost:<port>/<repo>/<n>.html` and it is right for every
  instance with no config file; unset or not a port (tests, a host run), the link is the path `/<repo>/<n>.html`. (b) A base URL in the repo config [not chosen:
  the port is per instance, so every repo file would repeat it and could drift from `.env`]. (c) The path only [not chosen: not clickable from the ask].
- **Options (which PRs).** (a) Every run that reaches the human review gate, YOLO or not [chosen, operator]: `walkthroughDecision` (`lib/policy.ts`) builds when the repo gitignores
  `/.pr-walkthroughs/`. A YOLO run that merges never reaches the gate and gets none; one that stopped for a person gets a page whatever its size. (b) A size threshold, the skill's ~800 lines
  or 100 lines for YOLO runs [not chosen: the operator asked to skip only the runs nobody reviews; an earlier draft had a 100-line rule for YOLO and was dropped the same day].
- **Options (rebuild).** (a) Rebuild after each change round that pushed a new head [chosen]: the page matches the head of every ask. The ask loop's `k` also counts 2-hour
  polls, so the step runs only when the head commit differs from the commit the page was built for. (b) Build once [not chosen: the ask would link a page of an old diff].
- **Decision.** cf@10 is registered beside cf@8 and cf@9 (bodies and steps unchanged); `cf add` and `cf-debt` start cf@10. After `slot-release-0` and after each
  `slot-release-<k>`, when the head has no page yet, steps `walkthrough-check-<k>` (PR number, gitignore; removes the old `<n>.diff` and `<n>.html`),
  `walkthrough-<k>` (an agent writes `<repo main>/.pr-walkthroughs/<n>.json` following the skill), `walkthrough-render-<k>-<a>` (runs `render.py --data`). A rejected render goes back to the same
  agent thread once (`WALKTHROUGH_MAX_ATTEMPTS` 2; reason, last 2000 characters, journaled). The ask `human-<k>` gets the page as a second link `Walkthrough`.
  A run that never reaches the human gate (a YOLO merge) builds nothing.
- **Roles.** The writing agent's model is the repo config's `walkthrough` (`{instanceId, model}`), else the implementer's (`policy.walkthroughModel`); the language is the
  machine's `.pr-walkthroughs/config.json`, as in L77. It works in its own worktree `<branch>--walkthrough-<k>` (removed at the run's end like the reviewers'), under prompt `prompts/walkthrough.md`.
- **Failure never blocks the run.** The agent does not go through `runAgent` (a failure there asks a person, and the budget and pause gates would stop or hold the run
  for a page): a failed agent, a rejected render, a failed check, or a repo that does not gitignore the pages dir end in one step `walkthrough-skip-<k>` that logs
  `walkthrough: <task> PR #<n>: skipped: <reason>`; the ask goes out without the link, and a page that was rebuilt unsuccessfully is gone, not stale. The agent's spend counts toward the task's budget
  (its transcript carries the task id) but never stops it.
- **Where.** Pure `policy.hasWalkthrough`, `walkthroughDecision`, `prNumberOf`, `walkthroughPageUrl`, `walkthroughModel`, `walkthroughSkipLine` (table tests in `t3/tests/policy.test.ts`);
  `pipeline.ts` `walkthrough` flow; `lib/walkthrough-ops.ts` over the git port (`isIgnored`, contract test in `git.contract.ts`), the host port and the render port
  `lib/ports/walkthrough.ts`; scenarios in `t3/tests/pipeline-walkthrough.test.ts`; `t3/tests/step-names.test.ts` pins cf@10's steps (cf@8 and cf@9 snapshots unchanged).
- **Not changed.** The page format, the renderer and the page server (L80). Pages for PRs cf did not open.
- **Rollback.** Point the registered `cf` (`cf add`, `cf-debt`) back at cf@9 in `t3/workflows/cf.ts` and `make t3.deploy`; cf@10 runs finish as they are (`CF_WALKTHROUGH_PORT` is only read by it). Pages are gitignored files, `rm` them if wanted.

Reason: operator decision (2026-12-04), day watcher shift: a page for every run that reaches the human review gate, YOLO or not; none for a run nobody reviews (a YOLO merge).

## L84 — cf@11: a run whose step failed gives its slot back (amends L59, L75)

Need: a plain `e.step` that throws pauses the run at the engine level and no cf code runs. `P.isLiveStatus` counts `paused` as live, so the run
keeps its running slot, after the engine's last auto-resume (80 minutes) for ever; `holdSlotWhenBlocked` and L75 cover only `askPerson` (the gates and a failed agent step).

- **Options.** (a) Run every step with external I/O as `stepTry`, retry the idempotent ones with backoff, then ask a person like a failed agent step (retry / stop), and let that ask free the slot [chosen: the
  slot logic of L75 already exists, and the person sees the failure]. (b) Stop counting `paused` as live [not chosen: after a resume the run goes on with no slot, and `maxRunning` is exceeded]. (c) Free the slot
  from `cf-watch` when it sees a paused run [not chosen: a second writer of the slot sets, and the run still resumes holding none].
- **Decision.** cf@11 is registered beside cf@8, cf@9 and cf@10 (their bodies and snapshots unchanged); `cf add` and `cf-debt` start cf@11. In cf@11 every step that does external I/O and can throw goes
  through `guarded` (`lib/pipeline.ts`): `stepTry` with `retry: { times, schedule }` for an idempotent step, `stepTry` without one for a step that must not run twice. After the retries (at once for the
  second kind) the run asks `<step>/failed` (kind `failure`, choices `retry` / `stop`, 3 days), through `askPerson` as `settleFailure` does for agents: unless `holdSlotWhenBlocked` it first frees the
  slot (`slot-release-failed-<step>`), and `retry` takes one again (`slot-failed-<step>-<i>`, no review cap check) and runs the step again as `<step>#<n>`; `stop` or no answer ends the run with
  `step <step> failed: <error>`.
- **Which steps.** `policy.stepClassOf(name)` (table-tested): `idempotent` = prompts, budget read, rebase, verify, e2e, red check, push, publish-pr (finds an open PR first), PR reads (`pr-poll`, `feedback`, `yolo-checks-read`),
  the stack's orphan stop, plan and stop, the merged base's plan, stop, base and drop, the revert-PR lookup; `once` = ready, merge and close, the stack start, the post-merge command, the live test (a second run could
  change the outcome or fail on the first one's effect); `plain` = the store and clock steps (ids, slots, pause, hold, locks) and the steps that already turn their failure into a value (`yolo-merge-<k>`, the
  revert request, the walkthrough). A name missing from the table is treated as `once`, and `step-names.test.ts` fails on it.
- **Retries.** `policy.STEP_RETRY`: 3 more tries, waiting 30 s, 60 s, 120 s (`Schedule.exponential("30 seconds")`), about 3.5 minutes in all. This replaces the engine's 5/20/80-minute auto-resume; a longer outage reaches the
  ask, which is the point (the run stops holding a slot) and costs a person one answer. ASSUMPTION: the numbers were not given; they are named constants, one place to change.
- **Slot held or not.** The ask frees a slot only when the run holds one: `policy.releasesSlotAtAsk` takes `isSlotHeld` (from cf@11; cf@9 and cf@10 ignore it, so their behaviour is unchanged). The body tracks it in
  `who.slot.isHeld` (taken at `slot-*` acquire, dropped at `slot-release-*` and at an ask that frees it; the body replays from the top, so it is rebuilt the same way). A step that fails before the start slot
  (`prompts`) or while the run waits at the review gate (`pr-poll-<k>`) therefore frees nothing, and its retry takes no slot.
- **Not changed.** cf@8 to cf@10 (a failed plain step still pauses the run in the engine, holding its slot; they end with their runs). The ask of a failed agent step. A store step that throws (it stays a plain step).
  The runtime lock and an agent thread a run holds while it waits at the ask are kept, as at the other asks.
- **Engine port.** `stepTry` takes `{ retry: { times, seconds } }`; the adapter maps it to `T3.step.try(name, { returns, retry: { times, schedule: Schedule.exponential("<seconds> seconds") } })`
  (`Schedule` is a T3 global, passed in by `cf.ts`); the fake engine runs the body up to `times` more times and advances its clock by the backoff. Not checked on a live T3 server (the `engine` live scene does not
  fail a retried step on purpose): the first cf@11 run that hits a failing step shows it.
- **Slot FIFO.** Not built on it: that task had not merged when this one was written (no commit in the history), so the re-acquire goes through the same `acquire` as the L75 asks, which the FIFO change will then also cover.
- **Versions.** cf@8, cf@9 and cf@10 stay registered until `cf ls --all` shows none of their runs unfinished. One body switched on `version`; `t3/tests/step-names.test.ts` pins all four, and cf@11's happy paths equal cf@10's.
- **Rollback.** Point the registered `cf` (`cf add`, `cf-debt`) back at cf@10 in `t3/workflows/cf.ts` and `make t3.deploy`; cf@11 runs finish as they are. Runs of cf@11 are not resumable once cf@11 is deleted: keep it registered until `cf ls --all` shows none unfinished.

Reason: operator decision (2026-12-04), task T-0106.

## L85 — Run slots are handed out in strict FIFO order per repo (amends L51, L75)

Need: waiters for a running slot were woken together by `signalAll("cf-slot")` (and a ten-minute timeout) and the first `slot-<phase>-<i>` step to run took the slot,
so the order was random and an early task could starve behind later ones.

- **Options.** (a) A per-repo queue of run ids in the store, checked inside the existing slot step [chosen]: no step name, step type or cf version changes, so cf@8, cf@9, cf@10 and
  cf@11 runs get it with a `make t3.deploy`. (b) A new cf version with a ticket step [not chosen: a live run would need the old body kept for no gain]. (c) Wake one waiter
  at a time with a targeted signal [not chosen: `signalAll` is the only signal the engine port has, and a lost wake-up would strand the run].
- **Decision.** Store entry `cf/slots/<repo>/queue` (run ids, request order). Inside `slot-<phase>-<i>` a run joins at the tail if it is not queued, and takes a slot only as the
  head of the queue with room under `maxRunning`; on taking it, it leaves the queue. A run that asks again after a spec/plan gate or a failed-step ask (cf@9 re-acquire, L75) or
  after a human change round holds no slot and is not queued, so it joins at the tail. Ended runs drop out of the queue like out of `running`, and `onEnd` removes the ending run.
  A run holding a slot is never queued.
- **Review cap.** A start slot refused by the review cap (L51 `wipReviewCap`) keeps its place in the queue but does not hold up the runs behind it: the head is the first queued live run the cap does not hold,
  so a re-acquire or a review's fix round (no cap check) passes it, and the capped run is first again once the cap frees (`onEnd` of a reviewing run signals `cf-slot`). Who is a start waiter is
  kept in `cf/slots/<repo>/starters` (run ids; set before the run joins the queue, removed when it takes the slot or ends), so any waiter can tell whether the run in front of it is held.
  The cap is judged per candidate (`isReviewCapReached(reviewing, live, <candidate>, cap)`), the same for every asker, never with the asker left out: a human-review fix round is itself in `reviewing`, and
  counting it makes the cap hold the start waiter ahead of it, so the two cannot each wait for the other.
- **Atomicity.** Waiters run their slot steps at the same moment (a signal wakes them all) and the store has no multi-key read-modify-write we use, so every write is one `entry.update` of one key computed from the value it is handed:
  join the queue (`joinSlotQueue`), take a slot (`slotHolders` on `running`, with the queue and starters the run read), leave the queue and the starters. The queue only grows at its tail, so a run that is first in a queue it read is still the
  head; a stale read can only make a run wait for the next signal, never take a slot it should not. A crash between taking the slot and leaving the queue replays as "already holding" and finishes the removal.
- **Wake-up.** A run that leaves the queue (it took the slot, or the cap refused it) with others behind it signals `cf-slot`, so the next head checks at once instead of at its ten-minute timeout
  (a waiter woken by the release that ran its step before the head's would otherwise have missed it).
- **Logs.** `<task> queued for a slot (run <id>), place <n> of <m>` when a run joins and is not granted at once; `<task> slot taken from the queue (run <id>), <n> still waiting` when it takes the slot after waiting.
- **Where.** Pure `policy.joinSlotQueue` and `policy.slotHolders` (replace `nextRunning`; table tests in `t3/tests/policy.test.ts`); `pipeline.ts` `tryAcquire` and `onEnd`; scenarios in `t3/tests/pipeline-slots.test.ts` (three waiters
  in request order, re-join at the tail, dead head, the cap, a concurrent write between a run's join and its grant).
- **Not changed.** The `running` and `reviewing` sets, the ten-minute wait, the hold and the runtime lock.
- **Rollback.** Revert the change and `make t3.deploy`: `nextRunning` comes back and nothing reads the queue. A leftover `cf/slots/<repo>/queue` or `starters` key is harmless: nothing reads it.

Reason: operator decision (2026-12-04): strict FIFO per repo, an early task must not starve behind later ones.

## L86 — The shell port ends the group an interrupted attempt left behind, through a pidfile (amends L59)

Need: a hot reload (`make t3.deploy`) or an engine interrupt re-runs every in-flight step while T3 stays alive. `ShellPort.runConfigured` spawns `sh -lc` in its
own process group and nothing ended that group when the step's fiber was interrupted, so the old verify/e2e ran beside the re-run in the same worktree (load, and
interference between the two). A container restart already kills everything; this is only the in-process re-run.

- **Options.** (a) A pidfile with the group id, killed by the next run of the same directory [chosen, human, 2026-12-04]: it needs no engine behaviour.
  (b) Kill on AbortSignal or fiber interruption [not chosen: whether the engine propagates either into `e.promise` is unverified].
  (c) Track groups in memory [not chosen: a reload re-evaluates the module and loses them].
- **Decision.** `runConfigured` reads the pidfile of its `cwd` before it spawns; if it names a live group (`policy.shouldKillGroup`), it sends SIGKILL to `-pgid` and logs one line. It
  writes its own group id after the spawn and removes the file when it settles, only if the file still names its own group (an attempt killed by its re-run settles after the
  re-run wrote its file). Same for every caller (verify, e2e, post-merge command, red-test base run). The file is `<git dir>/cf-shell-pids/<encodeURIComponent(cwd)>.pid`, so `git status` never sees it and `verify` still sees a clean tree. For a linked
  worktree `<git dir>` is the main repository's `.git`, not the worktree's admin directory `.git/worktrees/<name>`: the post-merge command (`live`) and the red check remove their worktree
  (`git worktree remove`, `prune`, which delete the admin directory) and add it again before they run, and a file in the worktree or in its admin directory would go with it, so the re-run would find
  nothing to kill. The adapter reads `.git` with `fs` (a directory, or the `gitdir:` line of a linked worktree's file) and spawns no git; a directory that is no work tree gets a hidden `.cf-shell.pid` in itself.
  A first draft kept the file in the worktree's own admin directory, then in the temp dir [not chosen: the spec asked for the git dir; the main repository's git dir meets both that and the re-add case].
  Pure parts (`pidfilePath`, `parseGroupId`, `groupOfStat`, `shouldKillGroup`) are in `lib/policy.ts` with table tests; the contract suite runs on the fake and the real adapter.
- **PID reuse.** A stale file may name a pid that now belongs to something else. Nothing is killed unless the group is alive, is not the server's own process, parent or group, and on
  Linux the process with that id (when it still exists) leads that group (`/proc/<pid>/stat`).
- **Not changed.** cf@8 to cf@11 steps and their types; no new workflow version.
- **Rollback.** Revert the adapter change: the pidfile is inert without a reader, and a leftover file is overwritten by the next run.

Reason: operator decision (2026-12-04): a pidfile in the worktree's git dir, minimal moving parts (for a linked worktree, the main repository's, found in review); no reliance on interruption propagation from the engine.

## L87 — The walkthrough agent gets cf's own verify result, and a verify record at the PR head is proof (amends L77, L83)

Need: miracare_monorepo PR #306 (T-0172) got a page whose proofs "verify green, 4300 tests" were `claimed` and "mobile gate before merge" `missing`, while the run's step `verify-1-1-2` passed at the PR head `888bcbb`. The repo's mobile CI (`mobile.yml`) runs only on `workflow_call` and dispatch, never on a PR, and the skill took only GitHub CI logs as proof.

- **Options.** (a) Hand the page's agent the run's own verify result and let the skill count it [chosen, operator, 2026-12-07]. (b) Run the mobile CI on PRs in miracare [not chosen: changes a repo's CI and its cost; the gate the run already passed would run twice]. (c) Only soften the skill's wording [not chosen: the agent would still have no evidence to open].
- **Decision.** `cycle` returns the verify record (`Check`) of the pass that ended it. `walkthrough()` fills the brief of `walkthrough-<k>` with `verifyCommand`, `verifyHead`, `verifyResult`, `verifyTail` (last 1500 characters) from pure `policy.verifyProofVars`; `policy.isVerifyProofFor(prHead, record)` is the rule: the record passed and its head is the PR head (a short sha of the same commit, at least 7 characters, matches). A failed record, a record at another head or none is worded "not proof". The skill: GitHub CI at the head stays the first source; when it shows nothing at the head, a cf verify result that passed at the PR's `headRefOid` is a `pass` proof with `by` = "cf verify · <short sha>"; anything else stays `claimed`. A later page (after a change round) is built from the new cycle's record.
- **The head.** The PR head is the worktree's HEAD at the time of the page (`git.head`, read in `walkthrough-check-<k>`): the branch was pushed at it, and unlike the handoff's `commit` it survives a rebase. The step's journaled type is unchanged (cf@10 and cf@11 steps keep their types), so a plan that builds carries the head in its `reason`, empty before (`policy.walkthroughHeadNote` / `walkthroughHeadOf`); no head, or an old journal, is no proof. A verify record at another commit is worded "not proof". The skill also makes the agent compare with `headRefOid`, which catches a commit somebody else pushed to the branch.
- **No version gate.** The change touches the text of one agent brief and a local return value of `cycle`. Journal keys are step names (`.ai_skills/t3-workflows/SKILL.md`, rule 2); no step is renamed, reordered or re-typed, so cf@10 and cf@11 get it in place and `t3/tests/step-names.test.ts` is unchanged.
- **Not changed.** Any repo's CI. Pages already rendered.
- **Rollback.** Revert the commit: the brief loses the section, the skill's old rule returns; nothing is persisted.

Reason: operator decision (2026-12-07): cf's own verify at the PR head counts as proof on the page.
