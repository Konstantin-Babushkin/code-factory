# Decision log v1 (archive)

v1 decisions superseded by L51/L52; kept for history; not binding. These entries describe the removed
v1 Python runner (file task store, `tick`, stage pipeline, `factory.yaml`, v1 clients, watchdog, dashboard,
daemon, manager, v1 YOLO) and are moved here verbatim, ids unchanged. `decision_log.md` keeps a one-line
stub per moved id, so old citations still resolve. The live log is `decision_log.md`.

## L03 — File-based task store, one writer

Tasks are a data structure in a dedicated directory (inside or outside the
target repo, set by config): one directory per task. The runner (`tick` and the
operator commands) is the only writer of task state; agents write only their
stage artifacts, through `code-factory report`. Reason: durable, diffable,
readable by agents and humans without a server; single writer avoids the
multi-writer drift observed in Gas Town.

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

## L11 — Monitoring baseline: structured logs + status + Telegram alerts

Structured JSON logs (task, stage, attempt, thread id, cost), `status --json`,
an append-only transition journal per task, and Telegram bot alerts on
`blocked`, `failed`, a task waiting at a human gate, budget breach and tick
silence. No metrics stack in v0. Reason: operator decision (2026-11-06).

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
