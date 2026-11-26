# Roadmap: code-factory

## Overview

code-factory is built by hand with gsd until its own loop works, then it processes its own backlog (L06). The phases follow the MVP build order in L20 (`docs/architecture/decision_log.md`), which reorders design v0 section 14: the lifecycle becomes a yaml stage pipeline (L18) before anything else depends on the old `Stage` / `TaskState` enums, then clients, then the full tick, then the code-only watchdog (L19) and debt feeder, then the dogfood run that proves the MVP-done condition. M0 (the `factory` container, `infra/factory/`) is shipped and recorded as Validated in PROJECT.md.

Scope authority is `decision_log.md` L01-L20. Out of the MVP: `ideal_decisions.md` (I01-I05). Where design v0 or workflow.md disagree with the log, the log wins (tech debt `2026-11-07-design-docs-old-lifecycle`).

## Baseline: old M1 (shipped 2026-11-06, pre-L18)

Not a phase of this roadmap. Phase 1 of the previous roadmap (typed models, file task store, pure lifecycle and dispatch policy on the fixed 13-state enums, operator CLI, `tick --dry-run`) was verified `passed` against the old scope (`phases/01-lifecycle-rewrite/01-VERIFICATION.md`: 663 tests, 3 import contracts kept). Its done status does not carry over: its lifecycle is exactly what L18 deletes (`Stage` / `TaskState` StrEnums in `models.py`, per-stage events in `lifecycle.py`, 498 table-test cases keyed to the old states). What stays valid and is reused as-is by Phase 1 below: the task store (atomic `task.yaml`, journal, `.tick.lock`, per-task load errors), config loading, the CLI shell and the operator command plumbing. What is rewritten: everything that names a stage or a state.

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work, one per L20 build-order step
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

- [x] **Phase 1: Lifecycle Rewrite** - Move the shipped core onto the yaml stage pipeline: loader/validator, `(stage, status)` state, `StageDone(outcome)`, `lifecycle dump|check` (completed 2026-11-09)
- [x] **Phase 2: Clients** - Typed git, T3, GitHub and Telegram clients, each with a fake (completed 2026-11-09)
- [x] **Phase 3: Full Tick** - Two-phase stage executors, RunLease, replay safety, gates, artifacts, reports (completed 2026-11-10)
- [x] **Phase 4: Watchdog, Alerts and Debt Feeder** - Code-only watchdog with closed runbook, Telegram alerts, tech-debt feeder (completed 2026-11-11)
- [ ] **Phase 5: Dogfood** - code-factory takes its own tech-debt tasks from queued to draft PRs on a pinned runner; an overridden pipeline runs; `stats` shows which stage fails and why

## Phase Details

### Phase 1: Lifecycle Rewrite

**Goal**: The task lifecycle is data. A yaml stage pipeline (shipped default, or a full `lifecycle:` override in `factory.yaml`) is loaded and validated, task state is `(stage, status)`, and the pure lifecycle interpreter routes a generic `StageDone(outcome)`, with no stage or state name hard-coded outside the pipeline file and `lifecycle.py`
**Depends on**: Nothing (old M1 core is the starting point; M0 container already complete)
**Decisions**: L18, L20, L04, L05, L14, L15, L16 (D-01 `stage_caps`, D-03 `on_reject`, D-04/D-05 re-expressed on `(stage, status)`)
**Requirements**: PIPE-01, PIPE-02, PIPE-03, PIPE-04, PIPE-05, PIPE-06 (REQUIREMENTS.md re-mapped by plan 01-01)
**Success Criteria** (what must be TRUE):

  1. `Stage` and `TaskState` enums are gone; `Task` carries `(stage, status)` with stage ids defined by the pipeline; `stage_attempts`, `stage_caps` and `stage_timeout_minutes` key on pipeline stage names; `make verify` passes
  2. `lifecycle.py` stays pure and interprets any valid pipeline through one `StageDone(outcome)` event (`ok|fail|needs_human|questions`) plus operator events; every transition has a named table test, rewritten from the old cases (the old 498-case matrix is not carried over blindly)
  3. The pipeline loader/validator rejects, with a load error rather than a runtime failure: a `consumes` name no earlier stage produces (`brief` is always available), a `gate_field` no consumed or produced schema declares, an unknown prompt placeholder (checked against `consumes` plus `$produces_schema`, `$feedback`, `$task`), an unknown `kind`, a bad `on_reject` / `on_fail` target
  4. `produces.fields` yaml specs build typed report models (`pydantic.create_model`; types `str|int|float|bool|enum|list[str]|path`), every artifact inherits `outcome`, and built-in `verify_log` / `rebase_result` schemas exist
  5. `code-factory lifecycle dump` prints the default pipeline and `lifecycle check` validates an override (a `lifecycle:` list fully replaces the default, no merging) with a nonzero exit and the offending stage on failure
  6. Operator commands, `status --json` and `tick --dry-run` still work against the new state shape; WIP cap and alert hooks read "waiting at a human gate of kind X" from the pipeline, and no module outside `lifecycle.py` names a stage or state (import-linter or AST test enforces it)
     Note (L22, plan 01-01): the `Status` enum and its two status sets live in the leaf module `status.py` (imports only `enum`; `models.py` and `lifecycle.py` import it), the one exception to "no stage or state name outside `lifecycle.py`" in the Goal and criterion 6.
**Plans**: 5/5 plans executed (superseded baseline plans are kept in `phases/01-lifecycle-rewrite/baseline-m1/`)

Plans:

- [x] 01-01-PLAN.md — L22 decision checkpoint, spec models, default pipeline + prompts, `lifecycle dump|check`, REQUIREMENTS re-map (wave 1)
- [x] 01-02-PLAN.md — switch models, lifecycle operator events, dispatch, store pinning, operations and CLI to `(stage, status)` (wave 2)
- [x] 01-03-PLAN.md — typed report models from `produces.fields` and every L18 load-time pipeline rule (wave 2)
- [x] 01-04-PLAN.md — `StageDone(outcome)` interpreter, runner events, answer/retry, config stage-key checks (wave 3)
- [x] 01-05-PLAN.md — AST guard that only lifecycle names stages/statuses, docs rewrite, docs debt resolved (wave 3)

### Phase 2: Clients

**Goal**: Every external tool the conveyor needs (git, T3, GitHub, Telegram) sits behind a typed client with a fake of the same interface, with vendor shapes and secrets contained inside the client
**Depends on**: Nothing functionally (L20: unaffected by the rewrite); typed models from Phase 1 only if a client result type is shared
**Decisions**: L08, L11, L12, L17, L18 (clients are what executors call), L03 (clients never write task state)
**Requirements**: CLIENT-01, CLIENT-02, CLIENT-03, CLIENT-04, CLIENT-05, ARCH-02 (re-scoped, P2-D08), ARCH-03, SEC-01
**Success Criteria** (what must be TRUE):

  1. The git client rebases a branch onto `base_ref`, commits leftovers, pushes and cleans up worktree and branch, verified against real temp git repos; clean and conflict outcomes are typed results
  2. The T3 client starts a worktree thread, sends a message and returns a typed `ThreadState` (idle / busy / waiting_for_answer / failed); the GitHub client opens a draft PR and returns PR state; the Telegram client sends an alert; `init` registers the target as a T3 project (L17)
  3. Each client ships a fake with the same interface; no CLI flag, JSON shape or vendor type appears outside its client module
  4. Tokens never appear in task store files, rendered prompts, logs or error text, proven by redaction tests at each client
  5. `make verify` passes with the import-linter contract that `clients/*` never import `lifecycle`, `tick`, or each other; an opt-in smoke run exercises the real `t3` in the container (live `gh` and Telegram smoke stay deferred, tech debt `2026-11-06-gh-telegram-live-smoke-deferred`)

**Plans**: 8/8 plans executed (02-02..02-08, 02-08 is gap closure; executed old plan 02-01 stays, see `02-01-SUMMARY.md`)

Plans:
**Wave 1**

- [x] 02-02-PLAN.md — tracer `init --checkout` through the real T3Client; core result types, ports, config fields, import guards, redaction plumbing (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02-03-PLAN.md — T3Client show/find_thread/start_thread/send against stub `t3` with recorded fixtures (wave 2)
- [x] 02-04-PLAN.md — GitHubClient (draft PR, find, state) and TelegramClient, live-probe debt (wave 2)
- [x] 02-05-PLAN.md — GitClient rebase/continue/abort, leftovers, lease push, cleanup on real temp repos (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02-06-PLAN.md — complete fakes and the shared fake/real port contract suite (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02-07-PLAN.md — opt-in T3 smoke in the container, L23 decision entry, docs, operator smoke checkpoint (wave 4)

**Gap closure** *(from 02-VERIFICATION.md and 02-REVIEW.md, 2026-11-09)*

- [x] 02-08-PLAN.md — CR-01 Telegram token leak (SC4/SEC-01), WR-05 T3 outcome-unknown timeouts, WR-03 staged conflict markers; deferred review findings filed as tech debt (gap closure, wave 1)

### Phase 3: Full Tick

**Goal**: `code-factory tick` drives a task through the configured pipeline to a draft PR at the final human gate, using two-phase stage executors and a persisted lease so a crash, stall or bad report never double-dispatches or loses a result
**Depends on**: Phase 1, Phase 2
**Decisions**: L18, L03, L05, L07, L08, L09, L12, L14, L16, L19 (the shared pure `health` module is built here; the watchdog consumes it in Phase 4), L11 (journal and structured logs)
**Requirements**: TICK-01, TICK-02, TICK-03, TICK-04, TICK-05, TICK-06, TICK-07, TICK-08 (usage-limit pause deferred, D-14), TICK-10, REPORT-01, REPORT-02, PROMPT-01, STAGE-01, STAGE-02, STAGE-03, STAGE-04 (amended by D-09 / D-10), E2E-01, E2E-02, OBS-02, OPS-11, OPS-12, ARCH-02 (re-mapped in 03-CONTEXT.md; TICK-09 -> idea, D-15; ALERT-* and WATCH-01 stay Phase 4)
**Success Criteria** (what must be TRUE):

  1. Stage kinds `agent`, `command`, `rebase`, `publish_pr` are resolved through the closed dict in `stages/registry.py`; executors implement `start(task, spec) -> RunHandle` and `poll(handle) -> Running | Done(StageResult)`, do I/O only through `clients/`, never write task state, and `stages` never imports `task_store` (import-linter)
  2. The `RunHandle` is persisted on the task's `RunLease` keyed `task + stage + attempt`; a tick that crashed after `start` re-attaches instead of dispatching twice; running `tick` twice with no external change dispatches nothing the second time; an overlapping `tick` is refused by the lock
  3. With a fake T3 client, repeated `tick` plus operator `approve` carries a task through the default pipeline to the `publish_pr` gate with a draft PR; gates `human|auto|none` work on any stage, `auto` reads the declared `gate_field` against `auto_gate_max_ambiguity`, and `on_reject` reruns the named stage with `$feedback`
  4. `code-factory report <task> <stage> --file` validates the artifact against the stage's `produces` schema and the runner writes it; an invalid report is rejected with its validation error; `path` fields are copied into the task store; prompts render `$produces_schema`, consumed artifacts and `$feedback`
  5. Retry with exponential backoff, attempt count and `last_error` persisted, ending in a failed status when exhausted; a running stage with attempts left and no lease is re-dispatched (closes tech debt `2026-11-06-run-failed-redispatch-gap`); budgets, ESTOP (`stop`/`start`), WIP cap at the final gate, `answer`/`retry`/`hold`/`resume` and PR merged/closed/changes-requested handling behave as in design v0, expressed on the pipeline
  6. Stall and health detection live in one pure `health` module over a read-only store view, used by `tick` reconcile; `health` imports neither `lifecycle` nor the writer half of the store and makes no subprocess or network calls (import-linter)
  7. One real run in the `factory` container takes a trivial task to a draft PR that the operator merges by hand (code-factory never merges)

**Plans**: 20/20 plans executed (03-16..03-20 are gap closure)

Plans:
**Wave 1**

- [x] 03-01-PLAN.md — tracer: tick dispatches one agent stage, `report` writes the artifact, tick applies StageDone(run_id); lease shape, composition seam, import contracts, log keys (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 03-02-PLAN.md — pure core: run-id replay, failed runs to queued with backoff (D-03), budget/backoff skips, PR-state events, the `health` module (wave 2)
- [x] 03-03-PLAN.md — agent executor: replay-safe start, adopt-or-send, nudge once, questions, `agent_run` primitives (wave 2)
- [x] 03-04-PLAN.md — command executor: detached file-based run with one retry (D-04) (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 03-05-PLAN.md — container readers: Claude transcript token usage (D-13), installed gsd version (wave 3)
- [x] 03-06-PLAN.md — source-control port completion, rebase executor driving the agent on conflict (D-09), publish executor (D-12) (wave 3)
- [x] 03-07-PLAN.md — report path copies and limits, store writers for artifacts, feedback, questions, answers, review, STOP, last_tick_at (wave 3)
- [x] 03-08-PLAN.md — schema bounds, yaml artifact rendering, runner-appended report contract, pinned PR body, D-10 order (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 03-09-PLAN.md — tick dispatch and reconcile for every kind, health handling, crash re-attach (wave 4)
- [x] 03-10-PLAN.md — answer, retry (decision checkpoint), reject feedback, stop/start (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 03-11-PLAN.md — tick guards and gates: ESTOP, config/gsd refusal, unreadable tasks, PR state at the final gate, budgets from token usage (wave 5)
- [x] 03-12-PLAN.md — verifier session (L08 decision checkpoint), fresh thread on the verifier model (wave 5)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 03-13-PLAN.md — scripted end-to-end run of the default pipeline (E2E-01) and the structured-log contract (OBS-02) (wave 6)

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 03-14-PLAN.md — L24, design v0, overview, requirements amendments, red-base idea (wave 7)
- [x] 03-15-PLAN.md — opt-in SC7 smoke in the container, operator merge, UAT and gsd probe record (wave 7)

**Gap closure** *(from 03-VERIFICATION.md and 03-REVIEW.md)*

- [x] 03-16-PLAN.md — tick never wedges: bare AgentIDEError counted (CR-01), prepare failures persist SetupFailed (WR-03), per-task isolation with traceback, poll before budget (WR-01) (gap wave 1)
- [x] 03-17-PLAN.md — boundary validation: zero-token `<synthetic>` records dropped (CR-02), verifier ok needs goal_met (WR-09) (gap wave 1)
- [x] 03-18-PLAN.md — usage read per agent provider via CompositeUsage, cost-unknown never refuses the tick (L25) (gap wave 2)
- [x] 03-19-PLAN.md — destructive git ops guarded by runner branch name plus worktree check (WR-05, decision checkpoint) (gap wave 3)
- [x] 03-20-PLAN.md — L25 and L24 amendments, tech debt for unfixed findings, `make verify` evidence; SC7 stays operator's (gap wave 4)

### Phase 4: Watchdog, Alerts and Debt Feeder

**Goal**: The conveyor runs 24/7 without silent failure: a code-only watchdog finds stuck or dead work with evidence and applies a closed runbook, the operator is alerted on every event that needs a human, and an empty feature queue is refilled from the target's tech-debt backlog
**Depends on**: Phase 3
**Decisions**: L19, L07, L11, L18 (watchdog and `health` import rules), L03 (watchdog never edits task files), L20, L21, L26
**Requirements**: ALERT-01, ALERT-02, WATCH-01, DEBT-01, DEBT-02, SCHED-01, SECRET-01 (re-mapped in 04-CONTEXT.md)
**Success Criteria** (what must be TRUE):

  1. `code-factory watchdog` runs the nine checks from the closed registry (`tick_silent`, `run_stalled`, `stuck_in_state`, `retry_loop`, `thread_missing`, `wip_over_cap`, `budget_breach`, `t3_unreachable`, `disk_low`); every finding is `{check, task, observed, threshold, source}`; thresholds and actions come from `watchdog.checks` in `factory.yaml` with built-in defaults
  2. Runbook actions are the closed set `alert` and `run_tick` (`retry_task` dropped, D-10); `run_tick` runs the tick command and a finding that survives it is alerted; every task file stays untouched (test compares the store before and after with a fake tick runner); the watchdog still reports when `tick` is dead
  3. One Telegram message per task + stage + status entry for: waiting at a human gate (with PR link at the final gate), blocked (with question), failed (with `last_error`), budget breach, tick silence; repeated runs do not resend; a failed send is retried a bounded number of times
  4. The watchdog adds the cross-process checks (tick silence, T3 reachability, disk) on top of the Phase 3 `health` module; no second copy of the stall logic; `health` / `watchdog` import contracts hold
  5. With nothing queued or running and the feeder enabled, exactly one `debt` task appears from `debt_feeder.source_glob` at the fetched base; a feature task queued later is dispatched ahead of it; the same backlog path is never queued twice
  6. `code-factory daemon` in the container schedules `tick` and `watchdog` with per-run timeouts, and the Telegram token reaches only the daemon and its watchdog runs (offline-tested; the live container check was skipped by the operator and is not confirmed)

**Plans**: 5/5 plans executed (requirements and success criteria re-mapped by plan 04-05 per 04-CONTEXT `<requirement_remap>`)

Plans:
**Wave 1**

- [x] 04-01-PLAN.md — tracer `code-factory watchdog` alerts a silent tick once; alert delivery (ledger, clip, bounded retry, lock); task events for gate, blocked, failed (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 04-02-PLAN.md — run_stalled with run_tick and re-check, store-unchanged proof; stuck_in_state, retry_loop, wip_over_cap, budget_breach with day_spend.json; t3_unreachable, thread_missing, disk_low (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 04-03-PLAN.md — tracer idle tick feeds one backlog item from the fetched base; ranking, lenient parsing, path key forever; SourceControl list/read at ref (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 04-04-PLAN.md — tracer `code-factory daemon` runs tick and watchdog with timeouts; telegram_token secret, token-scoped start script, entrypoint line (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 04-05-PLAN.md — operator live check in the container; L26; REQUIREMENTS and ROADMAP re-map; v0 §13, overview, operator guide (wave 5)

### Phase 5: Dogfood

**Goal**: The MVP-done condition from L20 (amended by L28) holds: code-factory takes its own tech-debt tasks from `queued` to draft PRs on a pinned runner, unattended apart from gate approvals, answers and the final human check, and an overridden pipeline runs; the runs leave enough recorded facts and a read-only `stats` view to see which stage fails and why
**Depends on**: Phase 4 (execution starts only after plans 04-03..04-05 are landed on `main` and this branch is rebased onto it; plan 05-01 Task 1 re-checks the Phase 4 shapes)
**Decisions**: L03, L06, L08, L10, L12, L13, L18, L20, L21, L24, L25, L28 (written by plans 05-01..05-06; number confirmed by plan 05-01)
**Requirements**: DOG-01, DOG-02, DOG-03, DOG-04, DOG-05, DOG-06, DOG-07 (re-mapped per 05-CONTEXT.md `<roadmap_remap>`)
**Success Criteria** (what must be TRUE):

  1. The runner executes from the `factory` image built by `make factory.build REF=<sha>` from `git archive` of that commit, never from the working tree, so a task that edits the code-factory checkout cannot change the runner mid-run; every journal line tick writes carries the runner's sha; the pin update and rollback sequence is in the operator guide (D-01..D-03)
  2. code-factory is configured as its own target with `verify_command: make verify`; the debt feeder with `debt_feeder.prefer: effort` queues its own tech-debt items, each carrying agent-set `Severity:` and `Effort:` labels that `make verify` enforces; one item reaches a draft PR with no operator input except the discuss and plan gate approvals, answers and the final human check; nothing is merged by code-factory and no task file is hand-edited (D-04..D-06)
  3. The shipped default pipeline is `discuss [H] -> plan [H] -> implement -> rebase -> run_checks -> ai_review -> acceptance_run -> human_review [H]`, printed by `lifecycle dump`; `acceptance_run` reproduces every acceptance check of the spec in a fresh session (not the implementer's thread), records case, command, expected and observed result and pass or fail in `acceptance_report`, and fails back to `implement` unless every case passed; tasks pinned before the rename keep their old stage names (D-09..D-11, L21)
  4. The draft PR carries every artifact `human_review` consumes (spec, implementation, verify_log, verdict, acceptance_report), a green `make verify` and a passing cross-model verdict (interim verifier is a fresh Claude session on another model while the Codex login stays deferred, tech debt `2026-11-06-codex-verifier-deferred`) (D-09)
  5. A `lifecycle:` override in `factory.yaml` that removes `acceptance_run` and adds a `command` stage passes `lifecycle check` and runs a task through the new stage list; the discuss and plan human gates are untouched (D-08, amends L20's "drop the `plan` gate" wording)
  6. Dogfood runs debt tasks until 5 reached `done`, `failed` or `cancelled` and at least one reached `human_review` with no operator input beyond gate approvals and answers, hard cap 10 tasks; failed and cancelled tasks count as data; `<tasks_dir>/templates/` stays empty during measurement, so the measured surface is the shipped prompts and default pipeline (D-05, D-07, D-18)
  7. `code-factory stats` is read-only over the task store: runs and `fail` rate per stage, cycle time and cost per task, text plus `--json`, pure aggregation with named table tests; it flags a recurring failure when the same (stage, failure kind) pair appears in at least `stats.flag_after` (default 3) distinct tasks, and the operator files the debt item by hand (D-16)
  8. The runner records the facts that cannot be derived later as optional typed journal fields: a closed `failure` kind, `diff` size when the publish stage finishes, `runner_sha` and `models` per run; run and task scores are pure derived views over the journal, `task.yaml` and the pinned pipeline (prompt and pipeline hashes computed on read); no separate score file, no LLM judge, no agent writes any record (D-12..D-15, L03)
  9. `code-factory export <task>` writes a finished task's replay fixture (brief, base sha, spec, artifacts, verdict, outcome) to `<tasks_dir>/fixtures/<task-id>/`, outside the target repo (L13); the replay runner is out of scope (D-17)

  Scope order: criteria 1-5 are the MVP gate (code in plans 05-01..05-03, proven by the run in 05-06). Criteria 6-8 and L28 are the minimum of the measurement add-on (plans 05-04, 05-05). Cut first if dogfood slips: 9, then the recurring-failure flag in 7, then 8.
  Boundary: shipped prompts and the default pipeline are samples; users own their overrides. The improvement loop is per installation (local `stats`, journal facts and export); there is no user telemetry. Dogfood measures only this repo, so a change to a shipped default stays a hypothesis until it has run on at least one other target repo (needs the L09 spike below).
  Deferred to `docs/ideas/`: failure-to-debt-task automation, replay benchmark with model comparison, LLM judge.

**Plans**: 5/6 plans executed

Plans:
**Wave 1**

- [x] 05-01-PLAN.md — Phase 4 shape re-check; tracer runner sha from `git archive` to every tick journal line; image built from one commit's archive, `make factory.build REF=`, pin update guide, L28 opened (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 05-02-PLAN.md — D-10 session decision checkpoint; tracer `acceptance_run` in a fresh session reproduces the spec's checks and the PR body carries its report; discuss and verifier prompts (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 05-03-PLAN.md — tracer stage renames `run_checks`, `ai_review`, `human_review`; criterion-4 override passes check and runs; L28 amends L18 and L20 (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 05-04-PLAN.md — tracer closed `failure` kind on the journal; `diff` at publish and `models` per run; L28 score facts (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 05-05-PLAN.md — tracer read-only `code-factory stats`; recurring-failure flag; `export` replay fixture (wave 5)

**Wave 6** *(blocked on Wave 5 completion)*

- [ ] 05-06-PLAN.md — debt-label gate and Effort backfill; dogfood protocol guide; operator dogfood run checkpoint; run record in L28 (wave 6)

## Discarded: Phase 2 plans (old scope)

Plans are redone from the L20 scope. The six old plans (`02-01-PLAN.md` to `02-06-PLAN.md`) were deleted on operator instruction; they stay in git history.

Kept in `.planning/phases/02-clients/`: `02-01-SUMMARY.md` (record of the executed old 02-01) and `02-CONTEXT.md`. The context records P2-D01..P2-D10 decided for the old scope; treat it as input to the new discuss step, not as locked.

What already landed from old 02-01 and stays on `main` (commits 037bf05, c1ae5d5, 93e3b71): `process.run` with explicit env and mandatory timeout, secret redaction, `tests/stubs.py`, six import-linter contracts (ARCH-03 added, ARCH-02 re-scoped), the `smoke` marker and `make smoke`. The new Phase 2 plan starts from this code, not from scratch. Phase 1 may need to adjust the ARCH-01 / ARCH-02 contracts it touches.

## Spike candidates

Unverified behaviors listed in `decision_log.md` (L09, L19). Each is tagged with the earliest phase that depends on the answer. None has been spiked.

| Spike | Source | Needed by | Why it blocks |
|-------|--------|-----------|---------------|
| Do `/gsd-discuss-phase` and `/gsd-plan-phase` need a phase in the target's `.planning/ROADMAP.md`? A target without one may need a one-time bootstrap. | L09 | Phase 3 | Default `discuss` / `plan` prompt templates are written here; bootstrap decides whether `init` or the prompt creates the phase. Must be answered before any non-code-factory target |
| Do parallel tasks editing the same `ROADMAP.md` and `STATE.md` collide at rebase? Prompt or workflow must then avoid touching them. | L09 | Phase 3 | The `rebase` executor and `agent` prompts must either forbid those edits or resolve them; verified for real in Phase 5 |
| What does `/gsd-quick` commit into the worktree (planning docs, state files, only code)? | L09 | Phase 3 | Decides the `implement` prompt, leftover-commit handling in the git client and what `publish_pr` diff reviewers see |
| Where does `cost_usd` come from (T3 thread data, agent CLI output, nowhere)? | L19 | Phase 3 | Budget enforcement, structured logs (L11) and the cost line in the PR need it in Phase 3; the `budget_breach` check in Phase 4 depends on it |
| How is `check_every_minutes` registered with the scheduler (cron, systemd, T3 schedule)? Answered: `code-factory daemon` (D-13, L26) | L19 | Phase 4 | The watchdog must run independently of `tick`; registration mechanism decides `init` / container wiring |

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Lifecycle Rewrite | 5/5 | Complete    | 2026-11-09 |
| 2. Clients | 8/8 | Complete    | 2026-11-09 |
| 3. Full Tick | 20/20 | Complete    | 2026-11-10 |
| 4. Watchdog, Alerts and Debt Feeder | 5/5 | Complete    | 2026-11-11 |
| 5. Dogfood | 5/6 | In Progress|  |

## Milestone v2.0: T3-native cf (opened 2026-11-26)

Decision L51: the pipeline runs as a T3 workflow (`t3/workflows/cf.ts`, `cf@2`), next to the
Python runner until cutover. Design, mapping and live-check record:
`docs/design/t3-workflows.md`. Phase 5's open plan (05-06, operator dogfood run of the Python
runner) is superseded by Phase 6: the dogfood now runs on cf@2.

Shipped before the milestone opened (PR #68): cf@2 pipeline with gates, e2e, acceptance, slots,
pause, cf-watch, cf-debt, `t3/bin/cf`, `make t3.deploy` / `t3.test`, T3 pin 0.1.12.

- [ ] **Phase 6: Dogfood on cf@2** - code-factory's own backlog goes through cf@2: repo config
  for code-factory, debt ranking parity with the Python feeder (Severity/Effort/date/path,
  `prefer`), `lib/` changes picked up without a T3 restart, then debt tasks from queued to merged
  PRs. Done when 3 debt tasks merge through cf@2 with no operator edit to a run.
- [ ] **Phase 7: Parity gaps** - what cf@2 does not port yet, each as its own task through cf@2,
  one tech-debt item each (filed by Phase 8, L52):
  - base-owned paths at publish (L39): `docs/tech_debt/active/2026-11-26-cf-base-owned-paths.md`
  - spend limits (L24, or drop per idea 2026-11-10-drop-cost-tracking):
    `docs/tech_debt/active/2026-11-26-cf-usd-spend-limits.md`
  - YOLO merge after checks (L47): `docs/tech_debt/active/2026-11-26-cf-yolo-merge.md`
  - manager agent at gates (L49): `docs/tech_debt/active/2026-11-26-cf-manager-agent.md`
  - watchdog disk, T3-token and image-stale checks:
    `docs/tech_debt/active/2026-11-26-cf-watchdog-disk-token-stale.md`
  - stats/export: `docs/tech_debt/active/2026-11-26-cf-stats-export.md`
  - per-project stage list: `docs/tech_debt/active/2026-11-26-cf-custom-stage-list.md`
  - `cf init` creating the T3 project: `docs/tech_debt/active/2026-11-26-cf-init-creates-t3-project.md`
  - update without a drain (resolved): `docs/tech_debt/resolved/2026-11-26-update-sh-quiet-race.md`

  Done when each is ported or closed with a logged decision.
- [x] **Phase 8: Cutover** - drain the Python runner, drop `factory-daemon` / `factory-dashboard`
  from the entrypoint, delete the orchestration modules cf@2 replaced (tick, lifecycle reducer,
  task store, `clients/t3.py`, daemon, jobguard, watchdog), keep `code-factory` as `t3/bin/cf`.
  Done when `make verify` passes on the smaller tree and the container runs only `t3 serve`.
  Done 2026-11-26 (L52): all of `src/code_factory/` went, not only the orchestration modules;
  the image deploys cf@2 at start. The container check runs after the operator rebuilds the
  image.

| Phase | Status | Started |
|-------|--------|---------|
| 6. Dogfood on cf@2 | In Progress | 2026-11-26 |
| 7. Parity gaps | Not started | |
| 8. Cutover | Done (L52) | 2026-11-26 |
