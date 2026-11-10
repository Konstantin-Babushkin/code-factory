---
phase: 03-full-tick
plan: 16
subsystem: tick
tags: [tick, lifecycle, failure-handling, isolation, budget, gap-closure]
requires:
  - phase: 03-full-tick
    provides: "tick loop, RunFailed backoff (03-02), cost per run (03-11), 03-VERIFICATION gap 1 and review CR-01/WR-01/WR-03"
provides:
  - "lifecycle.SetupFailed: queued-only event that counts a failed start (stage_attempts +1, last_error, not_before) and fails the task at max_attempts"
  - "tick: bare AgentIDEError is a permanent run error; prepare failures (StageSetupError, any AgentIDEError after the transient ones) become CannotStart then SetupFailed with journal reason 'stage cannot start'"
  - "tick._isolated: reconcile, PR gate and dispatch steps are isolated per task; unexpected exception logs 'task step failed' with task_id and traceback, writes nothing; AssertionError propagates"
  - "tick._reconcile polls before the budget check; finished or errored runs are applied with cost, only a still-running run is cancelled for the budget"
  - "cli.JsonLogFormatter emits a traceback key when a record has exc_info"
affects: [03-17, 03-18, 03-19, 03-20]
actuals:
  tokens: 31000
  tasks: 3
  commits: 3
key-files:
  created:
    - tests/test_tick_errors.py
  modified:
    - src/code_factory/lifecycle.py
    - src/code_factory/tick.py
    - src/code_factory/cli.py
    - tests/test_lifecycle.py
    - tests/test_tick_dispatch.py
    - tests/test_tick_gates.py
    - tests/test_tick_tracer.py
    - tests/test_tick_budget.py
key-decisions:
  - "SetupFailed is a new lifecycle event legal only from queued; it does not touch attempt, cost_usd or the next run id, because no dispatch happened"
  - "Isolation catch-all writes no state (operator assumption kept); the unclassified-error-repeats-every-tick residual is for plan 03-20 to file as debt"
  - "A prepare that raises an unclassified exception removes the empty run dir it just created before re-raising, so the isolated step leaves nothing on disk"
requirements-completed: [TICK-03, TICK-05, TICK-06, TICK-07, TICK-08, OBS-02, OPS-12]
duration: 45min
completed: 2026-11-10
status: complete
---

# Phase 3 Plan 16: Classified, counted and isolated tick failures Summary

Every start failure tick can classify is now counted, backed off and ends in `failed`; one task's unexpected exception no longer aborts the tick for the others; a finished run's result survives the budget check.

## Tasks

| Task | Result | Commit |
| ---- | ------ | ------ |
| 1. Count every classified start failure (bare AgentIDEError permanent, SetupFailed) | done | 0fa1d4e |
| 2. Per-task isolation in the tick loops, traceback in JSON log | done | 2c7f84d |
| 3. Poll before the budget check | done | eff04c3 |

Each commit holds tests and code together because the pre-commit hook runs `make verify`; failing tests were written and seen failing before the implementation in each task.

## What changed

- `lifecycle.py`: `SetupFailed(error, max_attempts, not_before)` in the `Event` union, routed to `_setup_failed` (queued only; counts with `_count_failure`; at the cap the task is `failed` at the same stage with `not_before=None`). `Retry` recovers such a task (tested).
- `tick.py`:
  - `PERMANENT_RUN_ERRORS` now holds `AgentIDEError` (replacing `ThreadNotFound`); every chain keeps `TRANSIENT_ERRORS` first, so unavailable and outcome-unknown stay transient and change nothing.
  - `_prepare` returns `StageContext | CannotStart | Deferred`; `_dispatch` matches it; `_fail_setup` logs `stage cannot start` and applies `SetupFailed` with `REASON_CANNOT_START`. `_retry_not_before` now delegates to a shared `_backoff_end(task, stage_name, config)`.
  - `_isolated(task, step, call)` wraps the reconcile loop, the PR-gate check and the per-decision dispatch body (`_act_on_decision`). Whole-tick refusals (spend snapshot, gsd pin, lock) stay outside it.
  - `_reconcile` polls first. `Deferred`: nothing. `Finished`/`RunError`: applied with `run_cost` as before. `Running`: progress saved, then over-budget check, cancel, `_fail_over_budget`. The dispatch step then fails a finished task via the existing TASK_BUDGET decision (no second budget check). The budget warning carries a `reason` that a retry needs a higher `budget_usd.per_task`.
- `cli.py`: `JsonLogFormatter` adds `traceback` from `formatException` when `exc_info` is set; `LOG_FIELDS` unchanged.

## Tests

- `tests/test_tick_errors.py` (new): table test of a bare `AgentIDEError` raised persistently from show (prepare), show (poll), send and start_thread; the task ends `failed` after 3 attempts with the detail in `last_error`, and a second task on its own thread stays `running` with no attempts counted. Isolation tests for reconcile, dispatch and PR gate (other task proceeds, failing task's bytes unchanged, one `task step failed` ERROR with task_id, `reason` prefix and `exc_info`), plus `AssertionError` propagation.
- `tests/test_lifecycle.py`: SetupFailed table rows, legal-status set, event kind, attempt/cost/run-id untouched, Retry recovery.
- `tests/test_tick_dispatch.py`: missing artifact counted and backed off (rewritten from "changes nothing"), attempts run out to failed, `ThreadNotFound` and bare `AgentIDEError` from prepare counted, backed-off task takes no slot with `max_running 1`; `AgentIDEUnavailable` in prepare still changes nothing (existing test).
- `tests/test_tick_budget.py`: finished (implement and gated discuss), errored-after-nudge, busy-cancelled, unavailable-poll cases.
- `tests/test_tick_tracer.py`: formatter traceback present only with `exc_info`.

## Verification

`make verify` (run after the last commit): `1550 passed, 5 deselected in 130.49s`, exit 0. The pre-commit hook ran it again on each of the three commits and passed.

## Deviations from Plan

**1. [Rule 1 - Bug] Updated an existing gate test whose expectation the new behavior changes**
- **Found during:** Task 1 full `make verify`
- **Issue:** `test_changes_requested_rejects_to_the_on_reject_stage_with_a_pointer` seeds an `implement` task with no spec/plan artifacts; the rejected task now fails to start in the same tick, so the journal ends with `stage cannot start` instead of `pr changes requested`.
- **Fix:** the assertion checks the last two journal reasons `["pr changes requested", "stage cannot start"]`. Behavior under test (feedback pointer, queued at on_reject stage) is unchanged.
- **Files modified:** `tests/test_tick_gates.py`
- **Commit:** 0fa1d4e

**2. [Rule 2 - Missing critical] Empty run dir removed when prepare raises an unclassified exception**
- **Found during:** Task 2 (isolation test "changes nothing on disk for that task")
- **Issue:** `_prepare` creates the run dir before `executor.prepare`; a crash there left an empty `runs/01-<stage>` behind on every tick.
- **Fix:** `except Exception: remove_empty_run_dir; raise` after the classified branches.
- **Files modified:** `src/code_factory/tick.py`
- **Commit:** 2c7f84d

Otherwise the plan ran as written.

## Assumptions kept (operator may overrule)

All four plan assumptions were applied as written: the catch-all writes no state; `AssertionError` is not caught; the PR-gate loop is isolated too; only the `traceback` key was added to the formatter (extras allow-list of IN-01 stays debt). The residual debt (an unclassified error repeats every tick and a RUNNING task keeps its slot; IN-01 extras) is filed by plan 03-20, so no debt item was filed here.

## Known Stubs

None.

## Threat Flags

None. No new endpoint, auth path or file access; the traceback in logs is `formatException` output without locals.

## Self-Check: PASSED

- FOUND: tests/test_tick_errors.py, src/code_factory/lifecycle.py (`class SetupFailed`), src/code_factory/tick.py (`_isolated`, `_fail_setup`, `CannotStart`), src/code_factory/cli.py (`formatException`)
- FOUND commits: 0fa1d4e, 2c7f84d, eff04c3
