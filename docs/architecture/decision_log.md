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

## L03 — File-based task store, one writer

Tasks are a data structure in a dedicated directory (inside or outside the
target repo, set by config): one directory per task. The runner (`tick` and the
operator commands) is the only writer of task state; agents write only their
stage artifacts, through `code-factory report`. Reason: durable, diffable,
readable by agents and humans without a server; single writer avoids the
multi-writer drift observed in Gas Town.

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

## L07 — Deterministic tick, code-first watchdog

`code-factory tick` is plain Python and owns every task state transition. The
watchdog (`code-factory watchdog`, L19) runs deterministic checks and a closed
runbook; it never edits task files. Any scheduler (cron, systemd, a T3 schedule)
can call `tick` and `watchdog`. Reason: an LLM driving transitions is
nondeterministic, spends tokens every tick and can invent a transition; Gas Town
moved its patrols into code for the same reason. Operator decision (2026-11-06).

## L08 — One task = one T3 thread; tick sends agent stages

Each task runs in its own T3 Code thread with its own worktree
(`t3 thread start --worktree --branch --json`). For `agent` stages tick drives
the thread one message per stage (`t3 thread send`) and polls it
(`t3 thread show --json`); non-agent stages (`command`, `rebase`, `publish_pr`)
do not use the thread. The thread's agent may delegate inside the stage (e.g.
verify → Codex via delegate_task). Stage results come back through
`code-factory report`, which validates them and lets the runner write state
(L03). Reason: every task is watchable live in T3; transitions stay in code
(L07). Operator decision (2026-11-06).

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

## L11 — Monitoring baseline: structured logs + status + Telegram alerts

Structured JSON logs (task, stage, attempt, thread id, cost), `status --json`,
an append-only transition journal per task, and Telegram bot alerts on
`blocked`, `failed`, a task waiting at a human gate, budget breach and tick
silence. No metrics stack in v0. Reason: operator decision (2026-11-06).

## L12 — Final review via draft PR on GitHub

At the `publish_pr` stage the runner pushes `cf/<task>` and opens a draft PR
against the target's base branch, carrying every artifact the stage consumes (by
default spec, verifier verdict, verify output, cost). The target repo's CI is an
extra gate. The operator merges; code-factory never merges. Reason: review from
any device, CI as a second gate. Operator decision (2026-11-06).

## L13 — Task store lives outside the target repo

Default task store: a container volume, e.g. `/factory/tasks/<repo>/`. Runner
state (`task.yaml`, journal, artifacts) never enters the target repo's git;
agents cannot commit it by accident. Toolchain docs an agent writes into the
worktree (e.g. gsd `.planning/`) are the target project's own files and may be
committed there (L09). Backup = volume snapshot. Reason: operator decision
(2026-11-06).

## L14 — Prompt templates use stdlib `string.Template`

Stage prompts are `string.Template` files rendered with `substitute()` (fails on
unknown variables). No loops or conditionals in templates; logic stays in code.
Reason: no new dependency. Operator decision (2026-11-06).

## L15 — Runtime dependencies: pydantic + pyyaml

Task files, config, journal entries and agent outputs are pydantic v2 models;
YAML files are read with `yaml.safe_load` and written with `yaml.safe_dump`.
Dev-only additions: `types-PyYAML` and the pydantic mypy plugin for mypy strict.
Reason: stdlib has no YAML parser, and hand-written validation of nested task
and config shapes (enums, datetimes, leases) is more code and more bugs than a
schema library. Operator decision (2026-11-06).

## L16 — M1 gap resolutions

Gaps found when ingesting the design for Phase 1, closed as follows:

- D-01: optional `factory.yaml` key `stage_caps` per stage name; a missing stage
  means only `max_running` applies.
- D-02: task store from `--tasks-dir`, else env `CODE_FACTORY_TASKS_DIR`; no
  implicit default path.
- D-03: `reject` at a human gate reruns the stage named by that stage's
  `on_reject` (default: the gated stage); `--respec` restarts from the first
  stage. Reject notes become a `feedback` artifact rendered into the rerun
  prompt as `$feedback`.
- D-04: `Task.resume_state` is set on entering `held`/`blocked` and cleared on
  leaving; `hold` is refused on `held` and `blocked`.
- D-05: `cancel` is allowed from any non-terminal state (terminal = `done`,
  `cancelled`).
- D-06: `FactoryConfig` requires only `target`; every other section is
  optional until a later phase uses it.
- D-07: `Task` gains `title` and `created_at`; ids are `T-NNNN` (max + 1);
  slug is lowercase ascii, non-alphanumeric runs become `-`, max 40 chars.
- D-08: `task.yaml` is written atomically before its `journal.jsonl` line, so
  a crash loses at most one journal line, never task state.

Reason: closes M1 gaps found at ingest. Operator decision (Phase 1 plan
review, 2026-11-06).

## L17 — `init` creates the T3 project (O10)

`code-factory init` registers the target checkout as a T3 project
(`t3 project add <checkout>`); the operator does not do it by hand.

Reason: one setup step instead of two, and the conveyor can't start a task
thread without the project. Operator decision (2026-11-06).

## L18 — Lifecycle is a yaml stage pipeline

The task lifecycle is data, not a hard-coded table. `factory.yaml` may carry a
`lifecycle:` list; when present it fully replaces the shipped
`default_pipeline.yaml` (no merging). `code-factory lifecycle dump` prints the
default; `lifecycle check` validates an override.

Stage fields: `name`, `kind`, `prompt` (agent kinds), `run` (command kind),
`consumes`, `produces`, `gate: human|auto|none`, `gate_field`, `on_fail`,
`on_reject`.

Default pipeline: discuss (gate) -> plan (gate) -> implement -> verify_cmd ->
verify_review -> rebase -> review (`publish_pr`, gate). `verify` is split into
`verify_cmd` and `verify_review` so each stage has one artifact.

- **Kinds.** A `kind` maps to a `StageExecutor` in `stages/`, resolved by a closed
  dict in `stages/registry.py`. Kinds: `agent`, `command`, `rebase`, `publish_pr`.
  Executors do I/O through `clients/` and never write task state.
- **Two-phase executors.** `start(task, spec) -> RunHandle` and
  `poll(handle) -> Running | Done(StageResult)`. Agent stages already work this
  way (tick sends, then polls the thread); a command stage completes on first
  poll. The handle is persisted on the task's `RunLease`; the job key is
  `task + stage + attempt`, so a tick that crashed after `start` re-attaches
  instead of dispatching twice (replay-safe).
- **Artifacts.** A stage `consumes` named artifacts and `produces` one. An
  agent returns its artifact through `code-factory report <task> <stage> --file`;
  the runner validates it against the `produces` schema and writes it (L03, L08).
  The loader rejects a `consumes` name that no earlier stage produces (`brief` is
  always available).
- **Report structure is yaml-declared.** `produces.fields` maps field name to
  `{type, required, default}`; the model is built with `pydantic.create_model`
  (no new dependency, L15). Types: `str`, `int`, `float`, `bool`, `enum`,
  `list[str]`, `path`. A `path` value is copied into the task store and must
  exist; the store copy is the runner's record of what the stage produced, even
  when the agent also committed the file in the target repo (L09, L13). Every
  artifact inherits `outcome: ok|fail|needs_human|questions` from `StageReport`;
  the lifecycle routes on it and it cannot be removed. Built-in schemas exist for
  non-agent kinds (`verify_log`, `rebase_result`).
- **Prompts and structure stay in sync.** Prompts are `string.Template` files
  (L14). The runner renders `$produces_schema` (from the model's JSON schema),
  each consumed artifact by name, and `$feedback` into the prompt.
- **Alignment is a gate, not a stage** (L04). `on_reject` names the stage to
  rerun (L16 D-03).

Fixed in code, not configurable: the transition interpreter (pure
`lifecycle.py`), `tick` (L07), leases, retry/backoff, the journal, and the
single writer of `task.yaml` (L03).

Coupling rules (core must not depend on names a project can delete):
- No artifact or field name is special to core. `gate: auto` declares its field
  (`gate_field`, e.g. `ambiguity`); `publish_pr` renders every artifact it
  consumes. The loader rejects a `gate_field` that no consumed or produced schema
  declares.
- The loader checks each prompt template's placeholders against the stage's
  `consumes` plus the built-ins (`$produces_schema`, `$feedback`, `$task`); an
  unknown placeholder is a load error, not a runtime failure.
- Nothing outside `lifecycle.py` names a stage or state. WIP cap (L05), Telegram
  alerts (L11), the operator CLI (`--respec`) and the watchdog read "waiting at
  a human gate of kind X" from the pipeline.
- Stall and health detection is one pure `health` module over a read-only store
  view; `tick` and the watchdog (L19) both consume it. No second copy of the
  logic.

import-linter contracts: `stages` may import `clients` and `models`, never
`task_store`; `health` and `watchdog` import neither `lifecycle` nor the writer
half of the store, and make no subprocess or network calls (extends ARCH-02).

Consequence: `Stage` and `TaskState` enums become pipeline-defined stage ids,
task state becomes `(stage, status)`, and the per-stage events in `lifecycle.py`
collapse into a generic `StageDone(outcome)`. This rewrites `lifecycle.py`, its
table tests, and every caller of those enums (`stage_attempts`, `stage_caps`,
`stage_timeout_minutes`). It is the first step of the MVP build order (L20).

Not in the MVP, in `ideal_decisions.md`: plugins by import path (I01), remote
runner (I02), integration environment (I03), per-stage model and PR body knob
(I05). Add them only when a real project cannot be expressed as a stage list.

Reason: projects need different lifecycles, artifacts and alignment points; a
stage list with declared artifacts covers the common edits without a workflow
engine or plugin-loader machinery. Operator decision (2026-11-06).

## L19 — Watchdog: code checks and a closed runbook

`code-factory watchdog` is a command run by an external scheduler independent of
`tick` (cron, systemd or a T3 schedule), so it can report a dead `tick`. Each
run:

1. Run the configured checks. Each finding is
   `{check, task, observed, threshold, source}` so every alert carries its
   evidence.
2. Apply the runbook action mapped to each finding.
3. Send the alert (Telegram, L11).

Configured in `factory.yaml`:

```yaml
watchdog:
  check_every_minutes: 5
  checks:                               # closed registry of built-in checks
    tick_silent:    {threshold_minutes: 15, action: alert}
    run_stalled:    {threshold_minutes: 15, action: run_tick}
    stuck_in_state: {threshold_minutes: 240, action: alert}
    retry_loop:     {action: alert}
    thread_missing: {action: alert}
    wip_over_cap:   {action: alert}
    budget_breach:  {action: alert}
```

- **Checks** are mechanical facts only (timestamps, counts, exit codes, store
  invariants): tick liveness, time in state from the journal, run heartbeat,
  retry loops, lease/thread/worktree/PR consistency, WIP cap, budget, T3
  reachability, disk, stale tick lock, red base. Thresholds and actions are
  configurable; the check set itself is closed code. Checks are implemented once
  in the pure `health` module (L18); `tick` reconciles with the same module, and
  the watchdog adds the cross-process checks (tick silence, T3 reachability,
  disk) and works when `tick` is dead.
- **Actions** are a closed set: `alert`, `run_tick`, `retry_task`. They invoke
  runner commands; the watchdog never edits task files (L03).
- No LLM in the MVP. Adding enrichment later is I04.

Open for planning: how `check_every_minutes` is registered with the scheduler;
how `cost_usd` is sourced (unverified).

Reason: mechanical health checks are deterministic and free; an LLM per wake
costs tokens and is nondeterministic. Operator decision (2026-11-06).

## L20 — MVP scope and build order

Build order (design v0 §14 is reordered; M0 container is shipped):

1. **Lifecycle rewrite.** Move the finished Phase 1 core onto the yaml pipeline
   (L18) before anything else depends on the old enums: pipeline loader and
   validator, `(stage, status)` state, `StageDone`, `lifecycle dump|check`.
2. **Clients.** git, T3, GitHub, Telegram with fakes (M2); unaffected by the
   rewrite.
3. **Full tick.** Reconcile, leases, retries, budgets, ESTOP, reports, the four
   stage kinds, WIP cap.
4. **Watchdog, alerts, debt feeder.** Code-only watchdog (L19), Telegram alerts,
   debt feeder.
5. **Dogfood** (L06).

In the MVP: everything in L01-L19 above. Out of the MVP: everything in
`ideal_decisions.md` (I01-I05). The MVP must not block those; each ideal entry
names the constraint that keeps the door open.

MVP is done when code-factory takes one of its own tech-debt tasks from `queued`
to a draft PR unattended, and an overridden pipeline (drop the `plan` gate, add a
stage) passes `lifecycle check` and runs.

Existing `.planning` plans are redone from this scope.

Reason: the lifecycle rewrite is the one expensive commitment; doing it before
tick and the watchdog exist costs once instead of three times. Operator decision
(2026-11-06).

## L21 — Phase 1 lifecycle-rewrite simplifications

Closes four gaps in L18 found at the Phase 1 discussion:

- **Statuses are a fixed set in code**, not declared in yaml: `queued`,
  `running`, `waiting`, `blocked`, `failed`, `held`, `done`, `cancelled`. Stage
  ids exist only in the pipeline yaml; status names exist only in
  `lifecycle.py`. A task carries `(stage, status)`.
- **Outcome routing is one fixed rule**, no per-stage routing tables: `ok`
  advances to the next stage; `fail` goes to the stage's `on_fail` target, or
  retries the same stage until `max_attempts_per_stage`, then `failed`;
  `needs_human` and `questions` go to `blocked`.
- **The pipeline is pinned per task.** A copy of the resolved pipeline is written
  into the task directory at creation; later edits to `factory.yaml` or the
  shipped default do not change tasks in flight. Existing `task.yaml` files with
  the old `state:` field are not migrated; they fail to load (no task has run
  outside tests yet, ASSUMPTION: unverified).
- **The stage `gate:` in the pipeline is the only gate source.** `Task.gate`,
  `gate_default`, `add --gate` and `debt_feeder.gate` are removed. Debt tasks run
  the same pipeline; a different gate for them needs a different pipeline.

Reason: simplest, least-coupled option for each gap. Operator decision
(2026-11-07).

## L22 — Phase 1 representation choices

Closes the layout and representation points of L18/L21 found at Phase 1 planning:

- **Status vocabulary.** The `Status` StrEnum and its two status sets
  (`PARKED_STATUSES`: held, blocked; `FINISHED_STATUSES`: done, cancelled) live
  in the leaf module `status.py`, which imports only `enum`. `models.py` imports
  it to type `Task.status` and keeps the two `Task` invariants (held/blocked
  carry `resume_status`; done/cancelled carry no stage), written against the two
  sets, so `models.py` names no status. Every rule that branches on a status
  lives in `lifecycle.py`. No module under `src/code_factory/` other than
  `status.py` and `lifecycle.py` names a status. No module at all, `status.py`,
  `models.py` and `lifecycle.py` included, names a default-pipeline stage id
  (only the pipeline yaml does; the `StageKind` member `rebase` is kind
  vocabulary, not a stage id). Vendor wrappers in `clients/` are excepted from
  both rules. An AST test enforces them. Amends L21 "status names exist only in
  lifecycle.py".
- **Stage on a task.** `queued` carries the stage it runs next (a new task: the
  first pipeline stage); `running`, `waiting`, `blocked`, `failed` and `held`
  carry their stage; `done` and `cancelled` carry none. `answer` returns a
  `blocked` task to `queued` (the stage reruns with the answers); `resume`
  returns a `held` task to the status it was held from.
- **Pinned pipeline.** `<task dir>/pipeline.yaml` is written once at task
  creation and never rewritten. It holds the resolved stage list and each agent
  stage's prompt text, so neither a `factory.yaml` edit nor a package upgrade
  changes a task in flight. It is re-validated on every load; a missing or
  invalid copy is a per-task load error.
- **Modules.** The status vocabulary lives in `status.py`, spec models
  (`StageSpec`, `Pipeline`, field specs) in `models.py`, loading and validation
  in `pipeline.py`, report models in `reports.py`. ARCH-01 widens by exactly one
  leaf: `lifecycle` imports `models` and `status` and no other code_factory
  module; `status` imports only `enum` (AST test).
- **Prompt lookup.** A stage `prompt` is a bare `.md` file name, read from
  `<tasks_dir>/templates/` when that file exists, else from the shipped
  `code_factory/prompts/` (v0 §8). `$task` renders the task id.
- **Caps and timeouts.** `stage_caps` and `stage_timeout_minutes` default to
  `{}`; a stage without an entry is limited only by `max_running` /
  `stall_timeout_minutes` (as L16 D-01). Keys must name stages of the resolved
  pipeline.
- **Retry bound on `on_fail`.** `fail` routes to `on_fail` or the same stage,
  unless this failure brings the failing stage's failure count to
  `max_attempts_per_stage`; then the task goes to `failed` at that stage, so a
  verify -> implement loop is bounded.
- **Attempt counter counts failed runs.** `stage_attempts[<stage>]` counts
  failed runs of that stage: `StageDone(fail)` and `RunFailed` (crash, stall,
  missing report) add 1 to the failing stage's count first, then route; when the
  new count is `>= max_attempts_per_stage` the task goes to `failed` at that
  stage (default 3: the first two failures route on, the third fails). Dispatch,
  `approve`, `reject` (with or without `--respec`), `hold`, `resume` and
  `answer` leave it unchanged, so operator reruns neither consume nor refill
  the failure budget. `retry` (failed -> first stage) resets it to `{}`, since a
  failed task sits at the cap and would fail again on its next failure.
  `BudgetExceeded` goes to `failed` without counting. `Task.attempt` keeps
  numbering the runs of the current stage entry (dispatch sets 1, each
  `RunFailed` adds 1, `retry` sets 0) and caps nothing.
- **WIP cap (L05) from the pipeline.** The count is the tasks waiting at the
  gate of a `publish_pr` stage. At the cap, the stage right after the last gated
  stage before `publish_pr` (default: `implement`) is not dispatched; stages
  already past it continue.
- **Operator and PR events.** `approve` / `reject` act on `waiting`;
  `reject --respec` restarts at the first stage (L16 D-03). Phase 3 maps PR
  merged / changes requested / closed onto `approve` / `reject` / `cancel` at the
  final gate; `approve` at the last stage ends the task as `done`. `retry` keeps
  the old A-1 target (first stage, counters reset); the STATE.md Phase 3 item
  stays open.

Reason: smallest mechanism for each point (operator priority: simplicity,
maintainability, low coupling). Operator decision (2026-11-07; the `status.py`
leaf and failure counting chosen in chat, confirmed at the plan 01-01
checkpoint).

## L23 — Phase 2 client gap resolutions

Logs P2-D01..P2-D17, the four 2026-11-09 amendments made after research, and the
planner choices of Phase 2 (CONTEXT, RESEARCH and plans 02-02..02-07):

- **init (P2-D01, L17).** `init --target <url> --checkout <path>` (both
  required). `ensure_project` (`t3 project add`, already-exists = success) runs
  before `factory.yaml` is written; any T3 failure writes nothing and exits 1.
  No T3 project id is stored; the `t3:` block is optional and holds provider and
  model together.
- **Client shape and ports (P2-D02, P2-D17).** One class per client under
  `clients/`, built at the composition boundary through `from_environ`. Ports
  `AgentIDE`, `CodeHost`, `Notifier` and the neutral errors live in core
  `ports.py`; result types in `models.py`. Clients import only `models`,
  `ports`, `process`. `AgentIDE` extends the one-method `ProjectRegistry`,
  which `Operations` depends on (init is its only client call). Git has no port
  and no fake; `GitError` and `PushRejected` live in `clients/git.py`.
- **Fakes (P2-D03).** `tests/fakes.py` holds recording in-memory fakes;
  `tests/test_ports_contract.py` runs every scenario on the fake and on the
  real client behind a stub. The real client is the reference when they
  disagree.
- **Process, redaction, env (P2-D04, P2-D05, amendment 1).**
  `process.secret_values` (env names ending `_TOKEN`, `_KEY`, `_SECRET`,
  `_PASSWORD`) feeds every client's redaction. Child envs: t3 PATH and HOME; gh
  PATH and HOME plus `GH_TOKEN` only when set (gh's stored login is the
  default); git PATH and HOME plus `GIT_TERMINAL_PROMPT=0` and `GIT_EDITOR=true`;
  the Telegram token comes only from `TELEGRAM_BOT_TOKEN`. CLI JSON logs stay an
  allowlist (`LOG_FIELDS`) with the client keys added. Clients never add env
  values to the messages they send.
- **SC4 narrowing.** Phase 2 proves token redaction for client errors, log
  records and task-store files. The "rendered prompts" half of ROADMAP SC4 is
  deferred to Phase 3, where prompts are rendered, and is proven there.
- **T3 client (P2-D06, P2-D14, P2-D16, amendments 2-3).** Valued flags in
  `--flag=value` form, message on stdin, never the blocking wait flag.
  `start_thread` returns `ThreadStart(thread_id, run_id | None)`. A thread
  title's first word must be its branch. `find_thread(checkout, branch)` (the
  checkout is added because `thread list` must be scoped with `--project`; this
  amends P2-D14 and the CLIENT-02 wording, which named a one-argument lookup,
  and REQUIREMENTS.md CLIENT-02 is updated with this entry) matches the title
  first, then `show.branch`, over the 50 newest threads. `start_thread` runs
  that lookup and raises `ThreadBranchTaken` itself, because t3 exits 0 on a
  taken branch and fails later. `ThreadState` has nullable `branch` and
  `worktree_path` and a `link`. Status mapping is first-match-wins; an unknown
  status is an `AgentIDEError`. `ThreadNotFound`, `AgentIDEUnavailable`
  (server down, missing binary, a timeout on `thread list` or `thread show`)
  and `AgentIDEOutcomeUnknown` (a timeout on `project add`, `thread start` or
  `thread send`, where t3 may already have acted) are the classified errors; on
  `AgentIDEOutcomeUnknown` the caller checks `find_thread` or
  `show().latest_run_id` before repeating the call (amended 2026-11-09, plan
  02-08, review WR-05).
- **GitHub client (P2-D07 amended, P2-D15).** cwd = checkout; the PR body goes
  through `--body-file=-` on stdin. `PrAlreadyExists` is decided by gh's message
  text (gh checks open PRs only); `find_pr` uses `--state=all`. `state` is checked
  before `reviewDecision`. The client validates PR URLs (https, plain host, no
  userinfo). Core `PrRef` is vendor-neutral.
- **Import contracts (P2-D08).** ARCH-02 includes `ports`; `clients` are
  forbidden from lifecycle, tick, operations, cli, task_store, pipeline and
  reports; core modules import neither clients nor `process`. An AST allowlist
  pins what `ports` imports. Six contracts in total (ARCH-03).
- **L22 amendment: ThreadStatus is a core adapter-facing vocabulary, not a task lifecycle status.**
  Operator decision 2026-11-09 (P2-D17): `ThreadStatus`
  stays in core `models.py` so clients stay simple. This amends L22 "only
  status.py/lifecycle.py name statuses; models.py names none" to "models.py names
  no task lifecycle status". The AST status guard skips `ThreadStatus` member
  values, as the stage-id guard skips `StageKind` members, and still flags every
  task status name outside status.py and lifecycle.py, models.py included.
- **Telegram (P2-D09).** `alerts.destination` (renamed from the chat-id field);
  POST JSON; `NotifierError` never carries the URL (it holds the token) and is
  raised `from None`. Amended 2026-11-09 (plan 02-08, review CR-01):
  `from_environ` strips the token; `OSError`, `http.client.HTTPException` and
  `ValueError` from building, sending or reading the request, and from reading
  an HTTP error body, become a `NotifierError` that names only the exception
  class, because their text holds the URL with the token repr-escaped, which
  substring redaction cannot match.
- **Smoke (P2-D10, amended 2026-11-09).** Operator-run, marker `smoke`,
  deselected by `make verify`. T3 runs inside the container through
  `docker exec -i ... env -i PATH HOME` (`-i` keeps stdin, which carries the
  thread message): one short agent run plus one failed-run probe for a taken
  branch. Telegram runs against the real Bot API with the operator's throwaway
  test bot: one message and one bad-token call, skipped when
  `TELEGRAM_BOT_TOKEN` or `CF_SMOKE_TELEGRAM_CHAT_ID` is unset; credentials live
  only in the operator's shell. `make smoke` prints the probe lines.
- **Port guardrail.** A port grows a method only when a Phase 3 caller needs it.
  Vendor-status to `ThreadStatus` mapping stays inside the client. Revisit the
  port shapes when a second provider is actually added: the swap is a hypothesis
  today, the proven value is the test seam and the import boundary.
- **Git client (P2-D11, P2-D12, P2-D13).** Paths go through `git -C`. `rebase`
  returns `Clean | Conflict` and does no fetch: it rebases onto the local
  `base_ref` as it is, and keeping the base ref fresh is a Phase 3 executor
  concern. A conflict stays in progress and a repeated `rebase` returns the
  current `Conflict`. `continue_rebase` refuses while conflict markers remain
  in any unmerged or staged file, stages exactly the files it scanned, and
  continues without an editor (amended 2026-11-09, plan 02-08, review WR-03); `abort_rebase` is idempotent. Push is
  only `--force-with-lease` (`PushRejected`). `clean_up` runs worktree remove,
  prune, local branch, remote branch, each already-gone = success.
  `commit_leftovers` runs the target's hooks.
- **Research corrections.** `thread list` carries no branch, worktree, active
  run or pending count. `thread archive` does not exist in t3 0.1.7, so plain git
  cleanup is safe and the thread record stays stale. The CLI exposes no
  pending-question text (alerts use `last_message` plus `link`).
- **Live t3 probes (smoke run 2026-11-09, t3 0.1.7).** `show.branch` is set
  about 1 s after `start`; the title lookup finds the thread before that; a
  `start` on a taken branch exits 0 and the thread ends `failed` but keeps its
  `branch` (RESEARCH A5 was wrong, so `find_thread` also matches failed threads);
  after `clean_up`, `show` still reports `idle` with the stale branch and
  worktree path. Telegram: `sendMessage` to a group chat succeeds; a bad token
  gives `HTTP 401: Unauthorized: invalid token specified`. `project add` on an existing project exits 1 with
  `ProjectAlreadyExistsError` on stdout, not stderr; the client checks both.
- **Still unverified, tracked.** t3 derived fixtures and the send shape
  (`2026-11-09-t3-fixtures-partly-derived`), the 50-thread scan
  (`2026-11-09-find-thread-scan-limit`), live gh and git-push probes
  (`2026-11-06-gh-telegram-live-smoke-deferred`; its Telegram half moved to the
  smoke run). The SC3 vendor-leak check is one-time
  greps, not part of `make verify` (`2026-11-09-vendor-leak-guard-not-in-verify`).
  Transient error classes exist for T3 only; gh and Telegram classification
  waits for the live probes.

Reason: vendor shapes and secrets stop at thin, swappable clients; replay safety
comes from lookups the client offers (`find_thread`, `find_pr`, `rebase_in_progress`),
not from t3 or gh behavior. Operator decisions (2026-11-06 and 2026-11-09
discussions; amendments 2026-11-09 after research).
