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

Lookup order (2026-11-12, operator): the store's `templates/`, then the
operator's `<customizations>/templates/`, then the shipped `prompts/`. The first
file found wins and is pinned into the task's pipeline when the task is created.
`<customizations>` comes from `CODE_FACTORY_CUSTOMIZATIONS_DIR` (unset: skipped).
In the container it is the repo's git-ignored `customizations/` dir, bind-mounted
read-only at `~/.config/code-factory`; `make factory.up` creates it. Reason: one
operator runs several stores and wants the same personal overrides (e.g. a gate
note in Russian, `gate.md`) in all of them; a store override stays for a store
that needs its own. Shipped defaults stay in English.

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
  02-08, review WR-05). (Amended by L29: the first word is the task number;
  `find_thread` matches it and confirms the branch.)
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

## L25 — Token usage is read per agent provider

Gap closure of Phase 3 (plan 03-18, review CR-02 and 03-VERIFICATION gap 2).
Amends L24 "Cost is tokens times configured price (D-13)".

Context: runs use different providers: the `t3:` block for the task thread, the
`verifier:` block for each verifier run (L24). The only token source built is
the Claude transcripts (D-13), so a run on any other provider was priced from
Claude's records or not at all.

Options:

1. **Usage per provider (chosen).** `CompositeUsage` holds one `UsageSource`
   reader per T3 provider id; tick asks the reader of the run's provider.
2. **A full agent adapter port per provider** (start, send, show, usage).
   Deferred as speculative until a second implementer provider ships (L23 port
   guardrail).
3. **Claude-only.** Rejected: a non-Claude run is silently priced as zero.

Rules, as shipped by plans 03-17 and 03-18:

- **Port.** `ports.UsageSource` stays the per-provider interface;
  `code_factory.usage` holds `CompositeUsage`, `UsageUnknown`, `run_provider`.
- **Provider of a run.** `run_provider` returns the `verifier:` provider on a
  verifier stage and the `t3:` provider on every other stage (command and rebase
  included, their workdir is the task worktree).
- **Default provider.** A missing `t3:` block uses the composite's default
  provider, wired to `claudeAgent` in `cli.py`. ASSUMPTION: the container's T3
  project default is Claude (v0 O8); the operator may overrule.
- **No reader.** A run whose provider has no reader is cost-unknown: the tick is
  not refused, the run adds 0 USD to the task cost and the budgets, its terminal
  journal line has `cost_usd: null`, and tick logs `run cost unknown` naming the
  provider.
- **Day spend.** Sums each distinct reader once.
- **Unpriced model.** An unpriced model with real tokens from a registered reader
  still refuses the tick (D-13 fail-closed is unchanged).
- **Claude reader.** Drops zero-token records (`<synthetic>`, review CR-02).

Consequences:

- `budget_usd.per_task` and `per_day` cannot cap a provider that has no reader.
- The PR body cost line counts known spend only.
- `implement.md` is Claude-only (`/gsd-quick`); filed as debt
  `2026-11-10-implement-prompt-claude-only`, trigger: first non-Claude
  implementer.
- A malformed transcript usage line is skipped and logged, not refused (T-0047,
  amends L24 D-13).

Reason: the smallest mechanism that stops pricing another provider's run with
Claude's records and keeps the unknown visible in the log and journal, without
building a speculative adapter port. Operator decision (2026-11-10, gap review of
03-REVIEW and 03-VERIFICATION, option 1).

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

## L29 — Task threads carry live status through T3's MCP endpoint

The operator watches tasks in T3, but agentless stages (`rebase`, `command`) never
touch the thread, so a running task looks idle. The runner now sets thread
metadata on every stage transition, never by sending a message (a send starts an
agent turn, costs tokens and races the next stage's prompt).

- **Title.** `NNNN <stage> · <few words of work done>`, e.g.
  `0003 run_checks · client error branch tests`. Renamed on each transition, plus a
  failure mark when a stage fails. This amends L23: a title's first word is the task
  number, not the branch; `find_thread` matches on that number.
- **Settle.** A stage that passed and leaves no work for a human settles the thread.
  The next `thread send` brings it back to active by itself, so the runner never
  unsettles.
- **Needs a human** (gate, blocked question, failure the watchdog alerts on):
  `mark_unread`, never settle.
- **Archive** when the task ends (`done`, `cancelled`). This replaces the L24
  TICK-04 note "thread not archived" and bounds `find_thread`'s scan (debt
  `2026-11-09-find-thread-scan-limit`).
- **Failure handling.** Title, settle and mark_unread are cosmetic: a failed call is
  logged and the tick goes on, with no retry. A failed archive is logged and retried
  on the next tick. None of them writes `task.yaml` (L03).
- **Transport.** `t3` 0.1.9 has no CLI command for any of this; the CLI is a thin
  MCP client of the server's `/mcp` and exposes only list/start/send/show. The
  runner calls the MCP tools `t3_thread_update` (rename) and `t3_thread_organize`
  (settle, mark_unread, archive) itself, over MCP JSON-RPC with stdlib `urllib`
  (L15: no new dependency). All of it stays in `clients/t3.py`; the rest of the
  code sees typed calls.
- **Token.** A token from `t3 auth session issue --subject mcp-client` is refused
  on every change to our threads (`runtime_mode_escalation_denied`: its runtime-mode
  ceiling is `approval-required`, task threads run `full-access`), and no CLI flag
  raises the ceiling. The runner instead runs T3's own MCP OAuth flow headless:
  register a client (`/oauth/mcp/register`), mint a 5-minute pairing code with the
  standard scopes (`t3 auth pairing create`), approve with
  `{_tag: pairing-code, access: full-access}` (`/oauth/mcp/decision`), exchange the
  code with PKCE (`/oauth/mcp/token`). The token lives 30 days. It is runtime state,
  not an operator secret (L27): kept as a mode-600 file on the `factory-data`
  volume, re-minted 3 days before expiry or on a 401, the old session revoked. A
  failed re-mint sends one Telegram alert and the runner keeps working without
  thread metadata. No new privilege: anyone with a shell in the container can
  already run `t3 auth`.
- **Not used.** `thread send` status lines (agent turn per transition); Telegram
  progress lines (Telegram is for alerts, L11); waiting for upstream CLI commands
  (operator: don't).

Evidence (spike on a throwaway thread, t3 0.1.9, 2026-11-12): rename shows at once
in `show` and `list`, starts no run (`runCount` unchanged), survives the next turn,
keeps 99 characters and emoji; settle on an idle thread applies at once and the
thread stays in `list`/`show`; `send` to a settled thread starts a run and unsettles
it; an archived thread leaves `list`, `show` by id still works, `send` is refused
("is archived and cannot receive messages"), unarchive restores it; the OAuth token
renamed and settled a `full-access` thread; `t3 auth session revoke` makes it 401.
Pairing codes scoped to `orchestration:read/operate` cannot grant `full-access`.
The OAuth payloads (`client_id` format, `AuthMcpApprovalDecision`) are T3-internal
schemas: a contract test against the recorded shapes fails loudly on an upgrade.

Reason: T3 is the operator's main window; silent stages and a growing list of
finished threads both send the operator back to the shell. Operator decision
(2026-11-12).

**Implementation (T-0009).**

- **Outbox.** Every transition, from `tick` and from operator commands (`Operations`),
  queues one entry per task in `{tasks_dir}/thread_outbox/{task_id}.json` (title,
  organize action, attempts, last error). A newer entry replaces an older one, but a
  queued archive stays an archive. This replaces the `t3_archive_pending.json` file
  of the spec. The tick drains the outbox at the end of `_run_locked` on every return
  path, so a crash between the transition and the call replays on the next tick. An
  operator `cancel` or `approve` reaches T3 on the next tick, not at once. When a
  rename-only entry would replace a queued settle or mark_unread (a stage passes and
  the next one dispatches in the same tick), the tick sends the queued entry first,
  so the settle reaches T3 before the next stage's message.
- **Calls.** Rename first, then settle, mark_unread or archive. A failed rename,
  settle or mark_unread is logged (`thread status update failed`) and dropped. A
  failed archive stays queued with its attempt count and is retried every tick; after
  10 attempts it is dropped with `thread archive abandoned`. `ThreadNotFound` on
  archive counts as success. Nothing here writes `task.yaml` or the journal.
- **Token.** `{tasks_dir}/t3_mcp_token.json`, mode 0600, holds the access token, its
  expiry, the session id and, after a failed mint, the failure fields. A failed mint
  is retried at most once per hour. The watchdog check `t3_token` (alert only, on by
  default) sends one Telegram alert per failure episode.
- **Titles.** The pure helpers (`task_number`, `thread_title`, `session_title`) live
  in `models.py`, not in `thread_status.py`, because the stages import contract forbids
  `lifecycle`, which `thread_status` imports; `thread_status` re-exports them.
- **Rollback.** Revert the commits. At runtime, delete `t3_mcp_token.json` to force a
  fresh mint or `thread_outbox/` to drop pending updates; neither is task state.

## L30 — A static HTML dashboard, rendered by tick, served on host localhost

The operator wants one page that shows every task's lifecycle without a shell.
Each tick renders `dashboard.html` into the task store from the same data as
`status --json`, through a pure render function (table-tested). One row per task:
id, stage, status, time in stage, attempt, last error, thread title and PR link.
The page refreshes itself with a meta refresh. Rendering is not task state: a failed
render is logged and the tick goes on (L03).

- **Serving.** A stdlib `http.server` (L15) serves only that file, read-only, from
  the container. `compose.yaml` publishes it on `127.0.0.1:7332` of the host, next to
  T3's `7331`. Open it in a browser on the host or in a T3 preview tab.
- **Process.** Started by `entrypoint.sh` beside `factory-daemon`. It gets no
  secrets.
- **Not chosen.** A file opened by hand (no live refresh on the host); a LAN or
  tunnel port (needs auth); Grafana/Prometheus (new services); `status --watch`
  (a shell, which is what the operator wants to avoid).
- **Order.** Lands after L29 (T-0009), so the dashboard shows the thread titles and
  states L29 sets, and the two do not collide in tick's transition hook.

Reason: the T3 sidebar gives a glance per thread; detail across tasks still needs
the task store. Operator decision (2026-11-12).

**Implementation (T-0011).** Time in stage is the age of the task's last journal
entry (or `created_at`). The thread title is recomputed with `thread_title()` from
the current position, so a render makes no T3 call. The page refreshes every 30 s.
The server answers `503` until the first render and `404` for any path but `/`.
`start-dashboard.sh` unsets the Claude, Telegram and GitHub tokens before `exec`.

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

## L33 — `drain` takes no new work and lets started tasks finish

`stop` ends the tick before reconcile (Tick order, L24), so a run in flight is
never settled while STOP is set. There was no way to quiet intake and keep working.

- **Command.** `code-factory drain` creates a `DRAIN` file in the task store;
  `undrain` removes it. Both are idempotent, need no config and no tick lock, like
  `stop` and `start`. `DRAIN` and `STOP` are independent; STOP still wins.
- **Tick.** With DRAIN present tick reconciles, settles gates and dispatches as
  usual, with two exceptions: the debt feed is skipped (log `feed skipped: DRAIN
  present`), and a task that never started is not dispatched (decision reason
  `draining`, checked before the budgets). It takes no stage slot.
- **"Never started".** A `queued` task with no `thread_id` (`lifecycle.is_unstarted`).
  A task that has a thread keeps advancing, including to its next stage.
- **Quiet for L31.** The host update uses `drain` instead of `stop`, then waits for no
  task `running`; `undrain` after the swap. Amends the L31 Quiet bullet.

Not chosen: block all dispatch (started tasks would freeze between stages); block
only the feed (queued tasks would still start).

Reason: the operator needs the conveyor to wind down without freezing started work.
Operator decision (2026-11-13).

## L34 — A human-gate report carries its gate note, and the report command checks it

Agents at a human gate wrote the pitch only in their thinking and then showed the
bare "Approve discuss?" buttons (T-0020, T-0022). A prompt line saying "not in
your thinking" did not stop it.

- **Field.** An agent stage with `gate: human` gets an optional `gate_note` string
  in its report schema. It is reserved: a pipeline may not declare it, and it stays
  out of artifact blocks and the PR body.
- **Check.** `code-factory report` refuses an `ok` report at a human gate when
  `gate_note` is empty, has more than 8 non-blank lines, or misses a label. The
  labels are the `Label: <...>` lines of the task's pinned `gate.md`, so an operator
  override (for example Russian labels) sets its own. Other outcomes need no note.
  Tick's own re-read of `report.json` does not check it, so a report saved before
  this change still replays.
- **Showing it.** The prompt says to post the note as a chat message and to use the
  same note as the AskUserQuestion question text, followed by "Approve <stage>?".
  The click is matched on option labels only (`clicked_gate_label`), so the
  question text is free.

Not chosen: only putting the note in the question text, with no check (an agent can
still skip it); a stricter prompt alone (tried in `1f78af4`, did not hold).

Reason: the human decides the gate from this note; a missing note must fail loudly
at report time, not show up as bare buttons. Operator decision (2026-11-13).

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

## L36 — The dashboard refreshes in place and remembers the operator's view

The meta refresh of L30 reloaded the whole page every 30 s, which reset the
operator's scroll position and selection. The page now carries one inline,
constant script (no external source, no interpolated data) that every 30 s
fetches its own URL and replaces only the table block, so the rest of the page is
never reloaded. Amends L30.

- **View settings.** A "hide finished" checkbox and click-to-sort column headers,
  saved in the browser's `localStorage`. A blocked or empty `localStorage` leaves
  the page working with defaults.
- **Serving.** The refresh needs the page served over HTTP (`code-factory
  dashboard`, L30). A file opened by hand shows one render and does not update.
- **Failure.** A failed fetch leaves the page as it was and tries again later.

Not chosen: a `/tasks.json` endpoint with client-side rendering (a second
endpoint and a second renderer for one table, against L15); a longer meta refresh
(still resets the view).

Reason: the operator keeps the dashboard open to watch tasks and loses the view on
every reload. Operator decision (2026-11-13).

## L37 — The debt feeder stops while more than five tasks wait at the first gate

Amends L26 D-16 ("tasks waiting at a gate do not block feeding"). The feeder fed
whenever nothing was queued or running, so an operator who was slow at the discuss
gate saw specs pile up without bound. Now `feed` also skips while the number of
tasks waiting at the first stage (any kind) is above
`debt_feeder.max_waiting_at_first_stage` (default 5, so feeding stops at the sixth
waiting task). The count comes from the pipeline's first stage, not the stage name
(L18). A skip logs `debt feed skipped: first-stage gate backlog` at info with
`count` and `reason: limit N`.

Not chosen: counting only debt tasks (feature tasks waiting at the same gate cost
the same review time); a global config key (the cap guards only the feeder).

Reason: review bandwidth at the spec gate is the bottleneck (L04). Operator
decision (2026-11-14).

## L38 — A gate answer that arrives as a message is checked against the click

Live run T-0035 (2026-11-13): T3 delivered the first `Approve` click to the agent as
an `async-answer` user message, not as the question's tool result, although the
transcript held a completed question answered `Approve`. The gate prompt said "if the
human writes instead of clicking, ask again", so the agent asked again and the
operator clicked twice. Why T3 delivers a click that way is unverified (T3 side).

Now the prompt tells the agent to run `code-factory gate <id> approve|reject` first.
The command reads the click from the thread (L28, "Amended 2026-11-12"): success
continues as before; "not waiting at a gate" means a tick already applied the click,
so the agent ends its turn; no click means the agent answers and asks with buttons
again. Typed text alone still decides nothing. Amends the 2026-11-12 note that the
agent does nothing after Approve: it does nothing only when the click arrives as a
button result.

Reason: the transcript, not the delivery path, is the evidence of a click. Operator
decision (2026-11-14).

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

## L40 — The dashboard hides finished tasks by default and keeps the view in the URL

Most rows on the dashboard were done or cancelled tasks, and the operator wants to see
ongoing work by default from one link that stays good for days. L36 kept the view in
`localStorage`, which a T3 preview tab, a private window or another browser does not
share, so each one opened with every task shown. Amends L36.

- **Default view.** Finished rows (done, cancelled) render with `hidden`, and the
  "hide finished" checkbox starts checked. `?show=all` shows them.
- **View in the URL.** The checkbox and the column sort write `show`, `sort` (column
  index) and `desc` to the query with `history.replaceState`; a page load reads them
  back. `localStorage` is no longer used. The server already ignores the query (L30).
- **Staleness.** The render carries its time and a limit of two tick intervals
  (`tick.every_minutes` from `factory.yaml`). The page shows the render's age and
  marks it STALE past the limit, so a stopped daemon or an unreachable server shows.
- **Page updates.** The page carries a version, a hash of its shell, style and
  script. When a refresh fetches a different version, a "page code updated, reload"
  line appears: the in-place refresh swaps only the table, so an open tab would keep
  old code after a runner update (L31).

Not chosen: render on each request from the server (fresher than a tick, but moves
rendering out of tick against L30; revisit if two-minute freshness is too slow);
status chips in the URL (more than the operator asked for).

Reason: the operator keeps one bookmarked page open for days and wants only ongoing
tasks in it. Operator decision (2026-11-14).

## L41 — A supervisor restarts a dead daemon and the watchdog reports each restart

The daemon ran as a bare background child of the entrypoint. When it died, tick and
the watchdog stopped together, nothing alerted, and `restart: unless-stopped` did not
fire because `t3 serve` kept the container up (debt `2026-11-10-daemon-death-undetected`).

- **Supervisor.** `infra/factory/start-daemon.sh` (`factory-daemon`) runs
  `code-factory daemon` as a child in a loop. Exit 0 (clean stop) and exit 3 (another
  daemon holds the lock) end the loop without a restart; so does SIGTERM/SIGINT to the
  supervisor, which forwards SIGTERM to the daemon. Any other exit, including a signal
  death, restarts after `FACTORY_DAEMON_RESTART_DELAY_SECONDS` (default 30). At most
  `FACTORY_DAEMON_MAX_RESTARTS` (default 5) consecutive restarts; a run that lasted
  `FACTORY_DAEMON_STABLE_SECONDS` (default 600) resets the count. Past the bound the
  supervisor logs `giving up` and exits 1.
- **Exit code 3.** `code-factory daemon` returns 3 (`EXIT_LOCK_HELD`) when
  `.daemon.lock` is held, so a second `make factory.daemon` stops at once instead of
  looping. No other command changes its codes.
- **Restart log.** Each restart appends `<UTC %Y-%m-%dT%H:%M:%SZ> exit=<code>` to
  `<tasks_dir>/daemon_restarts.log`. Written by the supervisor; no task state.
- **Watchdog check `daemon_restarted`.** One finding per log line from the last 24
  hours, keyed `daemon_restarted:<timestamp as written>`, so the ledger sends one
  alert per restart and a wiped ledger does not replay old history. Unparseable lines
  are skipped with a warning. Config `watchdog.checks.daemon_restarted` (`action: alert`).
  The restarted daemon's first watchdog run is one interval after start, so the alert
  lands within `check_every_minutes` plus the restart delay.

Amends L26 D-13 (the entrypoint still starts `factory-daemon &`; it is now supervised).

Not chosen: the container exits when the daemon dies so `restart: unless-stopped`
restarts it (kills `t3 serve` and every running agent turn on each crash); an HB-01
host heartbeat now (the host has no Telegram token, L27, and needs a host install).

Residual: a supervisor that gave up, or died itself, is still silent; debt
`2026-11-16-daemon-supervisor-gave-up-silent` (next step HB-01).

Reason: smallest change that brings the conveyor back and tells the operator,
without touching `t3 serve`. Operator decision (T-0043 discuss gate, 2026-11-16).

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

## L43 — An invalid factory.yaml alerts the saved destination

`alerts.destination` lives in `factory.yaml`, so a file that failed to load
stopped tick, watchdog and daemon together and nothing could alert (debt
`2026-11-10-invalid-config-silences-alerts`).

- **What.** The watchdog keeps `<tasks_dir>/alerts_destination.json` (the
  `AlertsConfig` fields): written atomically after each valid load when it differs,
  deleted when a valid config has no `alerts` section. On a `ConfigError` the
  watchdog runs no checks and no tick, sends one `config_invalid:<12-hex sha256 of
  the error>` alert to that destination through the same `alerts.jsonl` ledger
  (so an unchanged error is sent once, a changed one again), logs `watchdog config
  unreadable` with `destination_source` `saved` or `none`, and exits 1. With no
  saved destination the alert is logged undeliverable only (HB-01 territory).
- **Daemon.** A `factory.yaml` that fails to load at start logs `daemon config
  unreadable` and schedules the default intervals (tick 2 min with a 30 min
  timeout, watchdog 5 min), so the watchdog keeps running. The daemon still reads
  the file once, at start.
- **Amends.** The 04-01..04-04 planner choices "the watchdog's one write is
  `alerts.jsonl`" (it now also writes `alerts_destination.json`) and "the daemon
  reads `factory.yaml` once at start, a broken file stops it" (it reads once, a
  broken file no longer stops it). Tick is unchanged: it still refuses a broken
  config with exit 1.
- **Not chosen.** B: read only the `alerts:` subtree of the broken file (fails on a
  YAML syntax error, the commonest breakage). C: a fallback destination in an
  env var or secret (operator setup, a second source of truth for the destination).
- **Residuals.** A store that never saw a valid config has no saved destination. A
  destination changed in the same edit that breaks the file alerts the old one.
- **Rollback.** Revert the commit and delete `alerts_destination.json`.

Reason: the operator must hear about a broken `factory.yaml`, the moment it is
most likely to be misconfigured. Task T-0044.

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

## L45 — A daemon job runs under a guard that kills everything it started

Answers the 2026-11-16 audit blocker: a timed-out `tick` left forked helpers running while
the daemon scheduled the next one. Killing the job's process group is not enough, because a
helper can call `setsid`/`setpgid`, and `run()` children (git, t3) already start in their own
sessions.

- **What.** `run_attached` starts the job as `python -m code_factory.jobguard -- <argv>` in
  its own session. The guard sets `PR_SET_CHILD_SUBREAPER`, runs the job, and when the job
  exits or the guard gets SIGTERM it SIGKILLs and reaps every descendant (found by walking
  `/proc` by parent pid) until none remain. Escaped and daemonized helpers are reparented to
  the guard, so they are found.
- **Timeout and interrupt.** The caller sends the guard SIGTERM, waits up to
  `GUARD_STOP_GRACE_SECONDS`, then SIGKILLs the group as a backstop. `run_attached` returns
  or raises only after the guard is gone, so the next job starts on a quiet system.
- **Why a guard process.** The daemon runs its jobs (tick, watchdog) in concurrent threads of
  one process. A subreaper in the daemon cannot tell one job's leftovers from the other job's
  live processes; one guard per job can.
- **Accepted.** Linux only (`/proc`, `prctl`); one extra interpreter start per job; a job's
  exit code is the guard's, so a job killed by a signal reports `128 + signal`; a missing
  program is detected before the guard starts. A helper stuck in uninterruptible sleep can
  outlast the guard's 5 s sweep, in which case the guard exits 125 and the group backstop runs.
- **Rollback.** Revert the change; `run_attached` goes back to the direct child plus group kill.
- **Amended 2026-11-17.** The guard sweeps only when the job is stopped (timeout, SIGTERM,
  interrupt), not when the job exits on its own. The command stage (L24, pid file
  re-attach) starts its `sh` wrapper detached so it outlives a tick; the clean-exit sweep killed
  it within a second and the stage hung until its stall timeout. Accepted: a helper that a
  cleanly exiting job leaves behind now survives; the timeout path, which L45 was written for,
  still kills everything. Operator decision (2026-11-17), option "sweep on stop only".

Not chosen: a subreaper in the daemon (breaks concurrent jobs); cgroup v2 per job (needs a
delegated writable cgroup, not available on the dev host and unverified in the factory
container); an env-token sweep (misses helpers that clear their environment).

Reason: the daemon must not start a job while the previous one's side effects still run.
Operator decision (2026-11-16).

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

## L47 — YOLO mode: a project without human gates, runner merges (supersedes L12 for YOLO projects)

Some projects can be developed without human review. `yolo: true` in a project's
`factory.yaml` (default `false`) removes every human decision from the pipeline
and lets the runner merge the PR. One flag per project; no per-task switch.

- **Gates.** The loader treats every stage except `publish_pr` with `gate: human`
  or `gate: auto` as `gate: none` and drops its `on_reject` and `gate_field` (L18
  rejects a `none` gate that has either). `lifecycle check` prints each stage with
  its effective gate (`name` for none, `name(gate)` otherwise), so nothing is
  hidden. No human gate means no `gate.md` note and no Approve/Reject
  buttons in the thread.
- **Merge.** The `publish_pr` stage still opens the draft PR and waits at it. On
  each tick, for a task waiting at the PR with state `open` while the live config
  has `yolo: true`, the runner first marks the PR ready (new `mark_ready`: reads
  the draft flag with `gh pr view --json=isDraft` and runs `gh pr ready` only for
  a draft, so CI that gates on non-draft starts early and `pr ready` idempotence
  is not relied on), then reads the PR's checks through the GitHub client (new
  `pr_checks`, typed result) and decides with a pure function
  (`yolo.decide_merge`):
  - any check failed or cancelled -> new lifecycle event `ChecksFailed`: counts one
    failure on the publish stage (like a stage `fail`, L22) and queues `on_reject`
    (default `implement`) with the failing check names as feedback; at
    `max_attempts_per_stage` the task is `failed` and the watchdog alerts. A plain
    `Reject` does not count attempts, so reusing it would loop forever. This holds
    whatever the waited time;
  - else any check pending -> wait;
  - else the task has waited at the PR for less than the settle time (5 minutes,
    `yolo.SETTLE_TIME`) -> wait (external CI may post its status after a fast
    workflow already passed, and `publish_pr` already records `pr_state: open`,
    so "seen on an earlier tick" is not a usable grace);
  - else -> squash-merge (new `merge_pr`: `gh pr merge --squash`, no
    `--delete-branch`: `clean_up` owns branch removal, D-11). This covers all
    passed, passed plus skipped, no checks and only skipped alike once the settle
    time is over. Skipped checks (gh bucket `skipping`, `CheckState.SKIPPED`) and
    absent checks are not evidence of a pass.
  The merged PR then flows through the existing `pr_event` -> `Approve` ->
  `clean_up` path (D-11); no second merge path. A `CodeHostError` from
  `mark_ready`, `pr_checks` or `pr_state` leaves the task alone and retries next
  tick, as today. Merging reads the live config, so removing `yolo: true` stops
  merging at once; gates are pinned per task at creation, so tasks created before
  the flag was turned on keep their human gates until they reach the PR.
- **Floor.** In the default pipeline the task reaches `publish_pr` only after
  `run_checks`, `ai_review` and `acceptance_run` passed. YOLO never skips those
  there; a hand-written `lifecycle:` override owns its own floor.
- **Not chosen.** Per-task `--yolo` flag (operator wants per-project). A
  hand-written `lifecycle:` override with `merge: auto` (no hidden rewrite, but
  every YOLO project copies the default pipeline and drifts). Merging on failing
  or pending checks.
- **Residuals.** A repo with no CI (or with only skipped checks) merges once the 5 minute
  settle time at the PR is over, on verifier verdict alone. A stage that ends `needs_human` or `questions` still goes to
  `blocked` and waits for the operator. A human reviewer's "changes requested" still rejects (existing
  `pr_event`). Reverting a merged PR is an operator action, never automatic. A
  merge the host refuses (e.g. branch protection) logs `yolo merge failed` every
  tick and the task stays waiting with no attempt cap; only the watchdog's at-gate
  alert makes it visible. Under YOLO every PR waiting on CI alerts as needs-human
  (debt: `docs/tech_debt/active/2026-11-17-yolo-waiting-pr-alerts-as-needs-human.md`).
  The head commit is not pinned (`gh pr merge --match-head-commit` is not used): a
  human push to the task branch in the seconds between reading checks and merging
  would land unchecked; by design only the runner pushes that branch. The debt
  feeder plus YOLO is a closed loop with no human in it (agents file debt, the
  feeder turns it into tasks, YOLO merges them), bounded only by
  `budget_usd.per_day` and the WIP cap; the operator keeps or removes the
  `debt_feeder` section. A token that cannot read checks or statuses looks like "no
  checks" and merges after the settle time: UNVERIFIED, run the smoke test with the
  real token before enabling `yolo: true`.
- **Amends.** L12 ("code-factory never merges") holds for every project without
  `yolo: true`; L04 default human gates apply unless `yolo: true`. I03's merge
  exception is separate and not promoted.
- **Rollback.** Remove `yolo: true`; behavior returns to human gates and human
  merge. Merged work stays merged.
- **Superseded by L54** for the T3 workflow (cf@3); the v1 runner this describes is gone (L52).

Reason: operator decision (2026-11-17); some projects are low-risk enough that
review bandwidth is the only cost of the gates.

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


## L49 — Manager agent for YOLO mode (amends L47 and L04)

A `yolo: true` project (L47) has no human to judge a spec or a plan, and an agent
that asks a question waits for the operator. An optional `manager:` section in
`factory.yaml` adds a manager agent that takes those judgements: it resolves the
discuss and plan gates and answers `questions` blocks. It is not a second
verifier; `run_checks`, `ai_review`, `acceptance_run` and the L47 merge rule stay.

- **Config.** `manager: {mode, provider, model, every_minutes, timeout_minutes}`.
  `mode` is `shadow` (default) or `autonomous`. Without `yolo: true` the section is
  a config error; `provider` and `model` go together or fall back to the
  `verifier:` section, and the manager model must differ from the `t3` model. There
  is no automatic promotion to `autonomous`: the human flips `mode` after reading
  `manager report`. `mode` is read live.
- **Own daemon job.** The manager runs as `code-factory manager run`, a third
  daemon job beside `tick` and `watchdog` (L19, L45), every `every_minutes` with
  `timeout_minutes`, only when `manager:` is configured. It acts only through
  `Operations.approve|reject|answer` with `Actor.MANAGER` (journal reason
  `manager approve` etc.), so the runner stays the only writer of `task.yaml`.
  The daemon starts it half a tick interval after tick, but runs drift back into
  phase, so an apply that finds the tick lock held polls it every second for up to
  30 s (`APPLY_LOCK_WAIT_SECONDS`); still held, it is deferred to the next run as
  before. Tick's own lock stays non-blocking.
- **Gates.** Manager gates reuse `GateMode.HUMAN`: with `manager` configured the
  YOLO rewrite keeps the human gate and its `on_reject` on agent stages and strips
  the rest as before. That is also the rollback path. A manager `reject` keeps the
  default `on_reject` and never respecs. In `autonomous` mode the gated stage prompt
  keeps the gate note but no longer tells the agent to ask the human with buttons: it
  ends its turn after the report (`gate_contract(..., asks_human=False)`), because the
  manager approves through `Operations` and a pending button question would block the
  next stage's turn. For the same reason every autonomous agent stage message, gated or
  not, tells the agent never to use AskUserQuestion and to report outcome `questions`
  instead. Before an autonomous apply (a stored shadow verdict included) the manager
  reads the agent thread: an open request becomes a logged escalation, not applied
  (`an open question in the agent thread; answer it there`); an unreadable thread
  records nothing and retries next run. A task the manager escalates is resolved by the
  human with `code-factory approve`/`reject` or through the desk. `shadow` and plain YOLO
  render the old text byte for byte (test `test_the_default_gate_contract_text_is_unchanged`).
- **One decision.** A candidate is a task waiting at an agent gate, or blocked on
  `questions` (`JournalEntry` now carries `event`, a string, and `outcome`, an enum). A fresh session
  thread on the manager's provider and model, on its own branch off the task
  branch (verifier style), reads the task and writes a verdict through
  `code-factory manager verdict`: `approve | reject | answer | escalate`, a reason,
  cited soul clauses, `reject_notes` or `answer_text`. A pure function forces
  `escalate` when no clause is cited, the outcome is `needs_human`, the verdict does
  not fit the candidate kind, or the stage already has 3 applied reject and answer
  turns (`MAX_MANAGER_TURNS_PER_STAGE`). A thread that fails, times out or gives no
  verdict after one nudge becomes `escalate`. An applied verdict that finds the task
  moved on (`IllegalTransitionError`) is recorded as not applied.
- **Thread close.** When a decision's run is released (record written), the manager
  session thread is archived with one attempt; a failure or a vanished thread is logged,
  never retried, and never blocks the release.
- **Soul.** Three layers in prompt order: the shipped floor of hard stops
  (`prompts/manager_floor.md`, not editable); the required global soul
  `customizations/soul.md` (read-only mount, L14: the human saves it on the host);
  the optional project soul `<task store>/soul.md`, written by the desk after a diff
  and an explicit yes. `manager run` fails loudly with the expected path when the
  global soul is missing. The hash of the assembled text goes into every record.
- **Decision log.** Append-only `<task store>/manager/decisions.jsonl` (L13), one
  writer: `decision` records and, in shadow, `human_outcome` records (or a `closed`
  record when the task ends or vanishes with no human approve or reject). Recent human
  reject notes and answers (at most `PRECEDENT_LIMIT` = 10) go into each prompt as
  precedents. The manager's own rejects and answers are written under their own
  headings (`## Manager reject notes`, `## Manager answers`) and are never
  precedents: guidance changes only through a human-approved soul diff.
- **Shadow.** Shadow logs the verdict and applies nothing; the human resolves the
  gate as today and the runner records the outcome: the first human approve or reject
  within the decision's gate visit. The decision id is keyed on the journal entry that
  entered the gate, so a hold and resume keep one decision (no second thread) and the
  scan stops when the task leaves the gate. `manager report` prints per-verdict
  agreement (approvals the human approved, rejects the human rejected), escalations
  followed by a human approve or reject on their own line, the count still waiting, a
  `closed` line for decisions whose task ended (or vanished) with no human approve or
  reject, and an `applied` line counting autonomous verdicts that were applied.
- **Holds.** `manager run` does nothing under `STOP`. Under a usage-limit pause or an
  exhausted `budget_usd.per_day` it starts no new thread and sends no nudge, while
  written verdicts are still applied. The day spend is the file `tick` writes, so it
  can be one tick stale.
- **Desk.** `code-factory manager desk` creates one persistent thread (task id
  `T-0000`, title `0000 manager desk`, branch `cf/manager-desk`) and stores its id.
  The human talks to it: why a decision was made, what is escalated, drafting the
  global soul (as text) and the project soul (after a diff). The thread may not have
  the `CODE_FACTORY_*` environment, so its prompt (and the decision thread's verdict
  command) carries an absolute `--tasks-dir` on every command and the global soul path,
  and tells it to run `test -f` on that path at the start of every conversation (the
  prompt is built once, the soul may appear later). The desk keeps the prompt it was
  created with: after an upgrade delete `<task store>/manager/desk.json` and the old
  thread in T3, then run `code-factory manager desk` again. Manager session threads are titled with the stage and candidate kind, so the
  discuss and plan decisions of one task differ. It needs
  `target.checkout`; without it the command fails with `DeskCheckoutMissingError`.
- **Alerts.** The watchdog holds needs-human alerts for a task whose autonomous
  manager decision is awaited, for at most `MANAGER_GRACE` (30 minutes) from entering
  the state. After an `escalate` record, or in shadow mode, the task alerts as a
  plain human gate.
- **Not chosen.** A tick hook (`Operations` takes the non-blocking tick lock and
  tick holds it, so a manager inside tick would deadlock). One long manager thread
  for all decisions (context grows across tasks, tasks mix). A per-task manager
  thread (the verifier-style fresh run per decision is replay-safe and the human
  gets the desk instead). A single editable brief (a copy of generic defaults
  drifts, the L47 pipeline-copy problem; the floor must stay outside what the human
  edits).
- **Residuals.**
  - A crash between applying a verdict and appending the decision record leaves an
    audit gap: the task journal still shows `manager approve`, while the decision
    log gets its record later from the sweep as not applied (debt: `docs/tech_debt/active/2026-11-18-manager-decision-record-after-apply.md`).
  - Semantic floor stops (scope, weakened tests, secrets paths) depend on model
    compliance; only shadow mode measures it.
  - Shadow compares verdicts only, not free-text answers.
  - The turn cap counts recorded applied decisions only, so it undercounts by one when
    the sweep records a decision after the apply.
  - A worktree whose removal failed once is marked released and not retried.
  - The decision prompt is not stage-aware: the e2e guidance shows at plan gates too.
  - Costs: manager and desk spend is not tracked per task (`cost_usd` and `stats`
    exclude it). The day spend file `tick` writes counts ALL Claude usage on the machine
    since midnight UTC (spike: $254 for a $0.35 task on a workstation), so on a shared
    workstation the manager's day-budget hold, like tick's own, trips on unrelated
    spend; UNVERIFIED for Codex usage.
  - Mode flips. A gate already waiting in `shadow` keeps its pending button question
    after a flip to `autonomous`; the open-question guard turns its verdict into a
    logged escalation, so the human answers in the thread. The reverse: a gate stage
    dispatched in `autonomous` has no button question, so after switching to `shadow`
    or removing `manager:` (the rollback) its waiting task is resolved only with
    `code-factory approve`/`reject`; the watchdog alert is the only prompt.
  - A non-UTF-8 or unreadable `soul.md` fails `manager run` with a typed error naming
    the path; an unreadable `start.json` forces an escalation instead of retrying.
  - Soul text goes into the prompt raw; it is the authority, from files the operator
    controls.
  - `manager_run` and `manager_desk` sit outside the ARCH-02/03 no-subprocess
    contracts (debt: `docs/tech_debt/active/2026-11-18-manager-run-outside-arch-02.md`).
  - A task's pipeline is pinned at creation (L21), so a task created under plain YOLO
    before `manager:` was added has no discuss or plan gate and the manager never sees
    it; only tasks created after the section is added get manager gates.
  - `manager run` finds the global soul through `CODE_FACTORY_CUSTOMIZATIONS_DIR`;
    unset means no manager.
  - The watchdog holds needs-human alerts for at most 30 minutes while an autonomous
    decision is awaited; a dead `manager` job alerts after that.
  - Every agent stage with `gate: human` becomes manager-decided, including stages of
    a custom `lifecycle:`; the decision prompt is written for spec and plan gates.
  - Precedents are the human's reject notes and answers only; shadow-mode human
    outcomes feed `manager report`, not the prompt.
  - The daemon builds its job list at start: adding `manager:` to a running daemon
    does nothing until the daemon restarts.
  - A file a report names (`spec_file`, `plan_file`) is inlined into the decision
    prompt from the runner's copy in the task store, capped at 20 000 characters; a
    path outside the task directory or an unreadable file becomes a note and the
    manager is told to escalate.
  - Spike 2026-11-18 (throwaway repo, real T3 desktop app, one task, `shadow` only):
    PASSED: desk creation; desk access to the task store and `code-factory`; a shadow
    decision on a real discuss gate (the prompt held the full spec text, the verdict
    command worked, `manager report` showed `approved 1 of 1` after a CLI approve); the
    daemon started `manager`, `tick` and `watchdog` and stopped cleanly on SIGINT.
    Desk access needed a wrapper that sets the environment; the desk prompt and the
    decision thread's verdict command now carry `--tasks-dir`, but decision threads
    still need `code-factory` on the agent PATH. Findings that are not the feature are filed as debt.
  - Still UNVERIFIED, run once by a human with the real `t3`:
    - [ ] UNVERIFIED: the global soul mounted read-only into the `manager` daemon job.
    - [ ] UNVERIFIED: a second `manager desk` call finds and reuses the thread.
    - [ ] UNVERIFIED: an `autonomous` run end to end after the fixes (the spike ran `shadow`).
    - [ ] UNVERIFIED: a manager on a Codex model.
- **Amends.** L47 ("removes every human decision") holds only without a `manager`
  section: with one, discuss and plan are decided by the manager, and the runner still
  merges. L04 (human gates by default) is amended for YOLO projects with a manager;
  every project without `yolo: true` keeps its human gates.
- **Rollback.** `mode: shadow` stops applying verdicts at once; it does not stop the
  manager, which still starts threads and logs decisions. Removing `manager` stops it:
  the `manager` job does nothing from its next run, and manager threads already in
  flight and their worktrees are not released (clean them by hand). Tasks pinned to a
  manager gate stay human-resolvable by `approve`/`reject`/`answer`, never stranded.

Reason: operator decision (2026-11-18); a YOLO project should run without a reviewer
and without rubber-stamping, and fidelity to the operator's judgement can only be
measured, so shadow mode comes first.

## L50 — `init` seeds Claude agents and prices

`init` wrote `t3`, `verifier` and `prices` empty, so every new store needed hand
edits before its first run (the verify stage failed without a verifier, and tick
refused any unpriced model).

- **What.** `init` writes `t3` = `claudeAgent` / `claude-sonnet-5-5`, `verifier` =
  `claudeAgent` / `claude-opus-5-5`, and `prices` for Sonnet 5.5, Opus 5.5 and Haiku
  5.5 (`src/code_factory/init_defaults.py`). The values land in `factory.yaml`, where
  the operator edits them; nothing is a hidden fallback in code, and stores that
  already exist are untouched. The "no prices" warning is gone, since `init` always
  prices.
- **Prices.** USD per 1M tokens from the Anthropic pricing page, 2026-11-17;
  `cache_write` is the 5-minute rate. Haiku is tiered by prompt length and
  `ModelPrice` holds one rate, so the over-100k tier is used (never under-counts).
  Haiku is listed because Claude Code runs background work on it and the day
  figure covers every Claude session in the container (L24 D-13). The prices go
  stale when rates change; the operator updates them.
- **Amends.** L24 D-13 "`prices` is configured" still holds (the file is the source);
  only what `init` writes changes. The verifier must differ from `t3` (the code
  refuses an equal pair), which Sonnet and Opus satisfy.
- **Not chosen.** Fallbacks inside the config model (hidden, change existing
  stores); `init` flags for models (editing the file does the same).
- **Rollback.** Revert the commit; stores keep the values `init` wrote.

Reason: a new store should run after `init` without edits to the agents and prices.
Operator decision (2026-11-17).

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
