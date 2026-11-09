---
phase: 03-full-tick
plan: 09
subsystem: tick
tags: [tick, dispatch, reconcile, crash-replay, health, backoff, redaction, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "executors for all four kinds (03-03, 03-04, 03-06), lifecycle events with run_id and not_before (03-02), store writers (03-07), render and PR body (03-08), health (03-02)"
provides:
  - "stages.registry.build_executors(*, ide, code_host_for, source_control, environ): closed dict over every StageKind"
  - "Tick._dispatch/_prepare/_render/_consumed: messages and PR bodies rendered from the store, redacted with container secrets before prompt.md, review.md and send"
  - "Tick._reconcile/_apply_finished/_apply_failure/_check_health: executor results and health verdicts become exactly one lifecycle event, side files written first"
  - "Tick._reattach/_start: a lease with sent_at null re-runs executor.start (replay-safe) and then saves the facts"
  - "TaskStore.read_run_file, TaskStore.remove_empty_run_dir"
  - "tests/tick_harness.py: Rig (fakes, clock, process log, seed helpers) for tick-level tests"
affects: [03-10, 03-11, 03-12, 03-13, 03-14]
actuals:
  tokens: 15800
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "attempt(): one generic wrapper turns transient IDE errors into Deferred and permanent per-run errors into RunError, for start and poll alike"
    - "decide with pure functions (gate_value_of, failure_feedback, unhealthy_error, is_retry_scheduled), act in Tick methods"
    - "compute the transition first (pure, may raise), write idempotent side files, then save_transition"
key-files:
  created:
    - tests/tick_harness.py
    - tests/test_tick_dispatch.py
    - tests/test_tick_reconcile.py
    - tests/test_tick_crash.py
    - docs/tech_debt/active/2026-11-09-t3-operation-names-are-free-text.md
    - docs/tech_debt/active/2026-11-09-crash-before-intent-save-orphans-a-run-dir.md
  modified:
    - src/code_factory/tick.py
    - src/code_factory/stages/registry.py
    - src/code_factory/task_store.py
    - tests/test_architecture.py
    - tests/test_task_store.py
    - tests/test_tick_tracer.py
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/active/2026-11-06-task-store-crash-windows.md
key-decisions:
  - "Feedback is written only when the failure schedules a retry (new task has not_before), so an exhausted task leaves no stale feedback for a later retry"
  - "A reattached start reads the message from the run's prompt.md instead of re-rendering, so the resent text equals the saved intent"
  - "ThreadNotFound while preparing a dispatch is 'stage cannot start' (task stays queued, logged), not a propagating error"
  - "Health is checked only on a Running poll result, after the lease progress is saved"
requirements-completed: [TICK-03, TICK-05, TICK-06, TICK-07, STAGE-01, STAGE-02, STAGE-03, STAGE-04]
duration: 65min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 09: Full tick dispatch, reconcile and re-attach Summary

**`code-factory tick` now starts any stage of any pipeline through a closed executor registry, turns every executor result and health verdict into one lifecycle event with its artifacts, questions, feedback and backoff, and re-attaches a crashed start on the next tick without a double send, launch or PR.**

## What was built

- **Registry (Task 1):** `build_executors` maps agent, command, rebase and publish_pr; a test asserts the key set equals `set(StageKind)`.
- **Dispatch (Task 1):** `_render` builds agent messages (brief raw, other consumed artifacts as yaml blocks, `$feedback`, `$produces_schema`, report contract) and publish bodies (pinned `pr_body`, cost, run count), then redacts with the container secrets. `prompt.md` is written for every kind, `review.md` for publish. A missing consumed artifact, checkout or worktree logs `stage cannot start` and changes nothing (the empty run dir is removed).
- **Error classification (Task 1):** `AgentIDEUnavailable` and `AgentIDEOutcomeUnknown` leave the lease for the next tick; `ThreadNotFound`, `SourceControlError` (incl. `PushRejected`), `CodeHostError`, `ProcessStartError`, `StageSetupError` after the intent save become `RunFailed` with backoff; anything else propagates.
- **Reconcile (Task 2):** `Finished` writes `questions.md`, writes `artifacts/<produces.name>.json` and clears `feedback/<stage>.md` on ok, derives the auto gate value from the report or a consumed artifact, and applies `StageDone`. Fail, `RunError`, stall and timeout compute `not_before = backoff_end(stage_attempts + 1)`, write `feedback/<on_fail or stage>.md` and apply `StageDone(fail)` or `RunFailed`; stalled or timed-out runs are cancelled through the executor first.
- **Re-attach (Task 3):** a Running lease with `sent_at` null runs `executor.start` again (find_thread, lease baseline, command marker files and find_pr make each start replay-safe) and saves the facts.

## Task Commits

1. **Task 1: closed registry and dispatch for every kind** - `5fa49a4`
2. **Task 2: reconcile mapping tests** - `6072f56`
3. **Task 3: crash re-attach tests and debt bookkeeping** - `02e86c4`

## Verification

`make verify`: `1397 passed, 4 deselected` (ruff lint and format, mypy strict, import-linter 9 kept, marker scan clean). New tests: dispatch 12, reconcile 24, crash 11, plus architecture and store additions.

Mutation check: disabling `_reattach` makes 7 crash and dispatch tests fail.

## Deviations from Plan

### Process

**1. RED and GREEN not committed separately.** The plan asks for `--no-verify` RED commits; this run forbids `--no-verify` and the pre-commit hook runs `make verify` (same call as 03-05..03-08). The reconcile and re-attach code shares `_start`, `_apply_failure` and `_commit` with dispatch, so it landed in the Task 1 commit; the Task 2 and Task 3 commits hold the tests and bookkeeping that pin it. Tests were written after the implementation, not before; the mutation check above stands in for the observed RED. No `test(03-09)` commit exists. Executed on the main tree, not in a worktree (orchestrator instruction).

### Auto-fixed Issues

**2. [Rule 3 - Blocking] Two small `TaskStore` methods.** `read_run_file` (a re-attached start reads the saved `prompt.md`) and `remove_empty_run_dir` (a stage that cannot start must change nothing for the task). Neither file was in the plan's list; both have store tests.

**3. [Rule 1 - Bug] Tracer tests became clock-dependent.** `FAKE_NOW` is a fixed date, and the real-clock tick now stall-checks every Running lease, so three tracer tests failed. The autouse fixture sets `fakes.FAKE_NOW` to the current time. The "crash before facts" row now expects exit 0 and a warning, as the plan said.

**4. [Rule 2] `ThreadNotFound` in prepare.** A vanished thread while reading the baseline would otherwise abort the whole tick every run; it is logged as `stage cannot start` and the task stays queued.

### Design notes

- Feedback is written only when the new task has `not_before` (retry scheduled); the plan did not say what happens on exhaustion.
- Redaction covers rendered messages and PR bodies as the plan requires; `questions.md` and `feedback/*.md` hold agent or command text unredacted (command tails are already redacted by the executor).
- `tick.py` is now 538 lines and holds rendering, dispatch, reconcile and event commit. It reads in four blocks, but the file is at the edge of "one concern per module"; 03-11 and 03-13 extend it, so consider splitting the render half into its own module before the next addition (surfaced, not done: the plan fixes the names in tick.py).

## Known Stubs

None.

## Threat Flags

None. T-03-09-01 is covered by the planted-secret tests (message, prompt.md, review.md, PR body), T-03-09-02 by the seven crash points, T-03-09-03 by routing every failure through `RunFailed` or `StageDone(fail)` with counting and backoff.

## Debt

- Resolved: `2026-11-09-t3-outcome-unknown-has-no-consumer`, `2026-11-09-run-dir-created-before-stage-setup-check`.
- Updated: `2026-11-06-task-store-crash-windows` (lease progress uses `save_task`, reconcile never reads the journal, `answer` notes share the reject-notes window).
- Filed: `2026-11-09-t3-operation-names-are-free-text` (nice), `2026-11-09-crash-before-intent-save-orphans-a-run-dir` (nice).

## Notes for later plans

- 03-10 `answer` must put the answers where the rerun prompt reads them (`feedback/<stage>.md` or the brief); `_render` reads only `feedback/<stage>.md`.
- 03-11 extends `_reconcile`, `_apply_failure` and the dispatch loop; cost goes into `StageDone`/`RunFailed(cost_usd)` built in `_apply_finished` and `_apply_failure`.
- Agent runs cannot be interrupted (t3 has no interrupt): a stalled run is failed and re-dispatched while its old turn may still run.

## Self-Check: PASSED

Commits 5fa49a4, 6072f56, 02e86c4 and files tests/tick_harness.py, tests/test_tick_dispatch.py, tests/test_tick_reconcile.py, tests/test_tick_crash.py present.
