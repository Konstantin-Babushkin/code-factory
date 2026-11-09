---
phase: 03-full-tick
plan: 02
subsystem: lifecycle-health
tags: [lifecycle, health, backoff, budgets, pr-gate, import-linter, python-3.14]
requires:
  - phase: 03-full-tick
    provides: RunLease, RunFacts, run_key, next_run_id, StageDone.run_id, Tick seam (plan 03-01)
provides:
  - "RunFailed and StageDone carry run_id, not_before and cost_usd; stale or replayed run-end events raise IllegalTransitionError"
  - "Failed run with attempts left goes to queued at the same stage with Task.not_before; Dispatch numbers the next attempt and clears it"
  - "decide_dispatches(tasks, pipelines, config, now, is_day_over_budget) with BACKOFF, TASK_BUDGET, DAILY_BUDGET skip reasons"
  - "BudgetExceeded from queued or running; PrObserved, Reject.pr_state, pr_event and waiting_at_pr_gate with the reject-loop guard"
  - "health.py: run_health, backoff_seconds, backoff_end, day_start, run_cost_usd, UnpricedModelError, is_over_task_budget, is_over_day_budget"
  - "ModelPrice, FactoryConfig.prices, TokenUsage, UsageSource port, UsageFormatError"
  - "import-linter contract fencing health (9 contracts kept)"
affects: [03-03, 03-05, 03-09, 03-11, 03-14]
actuals:
  tokens: 16700
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "backoff end is computed by the caller (health.backoff_end) and carried on the event, so lifecycle stays free of clocks"
    - "every run-end event adds its cost through one helper, rounded to 6 decimals"
    - "PR state at the final gate becomes at most one event, and an unchanged state becomes none"
key-files:
  created:
    - src/code_factory/health.py
    - tests/test_health.py
    - docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md
  modified:
    - src/code_factory/lifecycle.py
    - src/code_factory/models.py
    - src/code_factory/ports.py
    - src/code_factory/operations.py
    - src/code_factory/tick.py
    - pyproject.toml
    - tests/test_lifecycle.py
    - tests/test_dispatch.py
    - tests/test_models.py
    - tests/test_architecture.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Backoff doubling uses an integer shift (1 << (failures - 1)) instead of 2 ** n: mypy types int ** int as Any, and the shift stays integer with no float or overflow"
  - "Dispatch pause reasons live in one helper (_pause_reason) that returns the first match, then falls through to the existing slot rules; only SLOT_FREE consumes a slot"
  - "PrState moved above Task in models.py so Task and RunFacts can hold it; the enum itself is unchanged"
  - "BudgetExceeded checks no run id: it is a runner decision about the task, not a report from a run (tick cancels any live run in plan 03-11)"
patterns-established:
  - "Tests name table rows after the requirement (queued + run_failed -> queued with backoff)"
  - "A stale backoff never leaks: Dispatch, advance, retry, cancel, answer and BudgetExceeded set not_before to None; Hold and Resume keep it"
requirements-completed: [TICK-04, TICK-06, TICK-07, TICK-08, ARCH-02]
coverage:
  - id: D1
    description: "RunFailed with attempts left moves running to queued with backoff; exhausted ends failed; replay and stale ids refused"
    requirement: TICK-07
    verification:
      - kind: unit
        ref: "tests/test_lifecycle.py::test_transition_table_row (run_failed rows)"
        status: pass
      - kind: unit
        ref: "tests/test_lifecycle.py::test_a_replayed_run_failed_never_counts_a_failure_twice"
        status: pass
      - kind: unit
        ref: "tests/test_health.py::test_two_failed_runs_back_off_60_then_120_seconds_and_the_third_ends_failed"
        status: pass
    human_judgment: false
  - id: D2
    description: "dispatch skips with daily_budget, task_budget, backoff in that order, before the slot rules; boundaries are exact"
    requirement: TICK-08
    verification:
      - kind: unit
        ref: "tests/test_dispatch.py::test_backoff_ending_exactly_now_is_dispatchable"
        status: pass
      - kind: unit
        ref: "tests/test_dispatch.py::test_task_budget_skips_a_task_that_spent_exactly_the_limit"
        status: pass
      - kind: unit
        ref: "tests/test_dispatch.py::test_day_budget_is_checked_before_task_budget_and_backoff"
        status: pass
    human_judgment: false
  - id: D3
    description: "PR state at the publish gate maps to one event and a still-changes-requested PR cannot re-reject"
    requirement: TICK-04
    verification:
      - kind: unit
        ref: "tests/test_lifecycle.py::test_pr_event_maps_a_pr_state_at_the_final_gate_to_at_most_one_event"
        status: pass
      - kind: unit
        ref: "tests/test_lifecycle.py::test_a_pr_that_stays_in_changes_requested_never_rejects_twice"
        status: pass
    human_judgment: false
  - id: D4
    description: "health is pure: stall and timeout boundaries, backoff, pricing precision, unpriced model refusal"
    requirement: TICK-06
    verification:
      - kind: unit
        ref: "tests/test_health.py (23 test functions, parametrized to 50+ cases)"
        status: pass
    human_judgment: false
  - id: D5
    description: "health imports neither lifecycle, store, clients, process nor network modules"
    requirement: ARCH-02
    verification:
      - kind: other
        ref: "uv run lint-imports (9 kept, 0 broken)"
        status: pass
      - kind: unit
        ref: "tests/test_architecture.py::test_health_imports_only_models_and_the_standard_library_it_needs"
        status: pass
    human_judgment: false
duration: 40min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 02: Failure, Budget and PR-Gate Rules Summary

**Failed runs now wait in `queued` for a backoff end and re-dispatch under a new run key, budgets and backoff skip dispatch with a reason, PR states map to one event each without a reject loop, and one pure `health` module decides stall, timeout, backoff and cost.**

## Performance

- **Duration:** about 40 min
- **Completed:** 2026-11-09
- **Tasks:** 3
- **Files:** 3 created (health.py, test_health.py, one debt item), 12 modified (incl. 2 debt files moved)

## Accomplishments

- D-02: `StageDone` and `RunFailed` both carry `run_id`; a mismatching, stale or replayed event raises `IllegalTransitionError`, so a failure is never counted twice.
- D-03: `RunFailed` with attempts left returns the task to `queued` at the same stage with `not_before`; the next `Dispatch` is `<stage>:<attempt + 1>` and clears it. Exhausted attempts end `failed` with the run's error and no `not_before`.
- TICK-08: dispatch skips queued tasks for `daily_budget`, `task_budget` (cost `>=` per_task) and `backoff` (`not_before` strictly later than now), all before the WIP / stage cap / max_running rules; a backed-off task does not take a slot. `BudgetExceeded` now works from `queued` too.
- D-11: `pr_event` maps merged, closed, changes requested and open to `Approve`, `Cancel`, `Reject(pr_state=...)` and `PrObserved`, and returns `None` when the state equals the recorded one. Prohibition on unbounded paid re-dispatch holds: every re-send path is capped by `max_attempts_per_stage`, a budget, or this PR-state guard.
- ROADMAP SC6: `health.py` is pure (parameters only, no clock) and fenced by a new import-linter contract and an AST allowlist test. Contract count 8 -> 9.
- Two debts moved to `resolved/` in the fixing commit; `UsageSource` port and price/usage models are ready for plans 03-05 and 03-11.

## Task Commits

1. **Task 1: failed runs back to queued with a backoff end** - `b76573b` (feat)
2. **Task 2: the pure health module** - `e707b03` (feat)
3. **Task 3: budget and backoff skips, BudgetExceeded from queued, PR state events** - `55c2100` (feat)

## Verification

`make verify`: `1121 passed, 4 deselected` (ruff, mypy strict, import-linter 9 kept, marker scan clean). `uv run lint-imports`: `Contracts: 9 kept, 0 broken.`

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits not made separately**
- **Found during:** all three tasks (commit protocol)
- **Issue:** the plan's red policy asks for `git commit --no-verify` RED commits; the orchestrator instruction forbids `--no-verify` and the pre-commit hook runs `make verify`, which a commit with failing tests cannot pass.
- **Fix:** wrote the tests first and watched them fail (TypeError on the new `StageDone` shape; collection ImportError for `health`, then for `PrObserved`), then committed tests and implementation together in one `feat` commit per task. Same handling as plan 03-01.
- **Impact:** the `test(03-02)` commits named in the plan do not exist. See TDD Gate Compliance.

**2. [Rule 1 - Bug] `2 ** (failures - 1)` fails strict mypy**
- **Found during:** Task 2 verify
- **Issue:** `int ** int` is typed `Any` (negative exponents give float), tripping `no-any-return`.
- **Fix:** `backoff.base_seconds * (1 << (failures - 1))`, which is exact integer arithmetic. Values are identical to the plan's formula.
- **Files modified:** src/code_factory/health.py

**3. [Rule 3 - Blocking] Existing tests updated for the new signatures**
- `FactoryConfig`/`RunFacts` shape test in tests/test_models.py gained `pr_state`; `decide_dispatches` callers in tests/test_dispatch.py pass `FIXED_NOW`; tick.py and operations.py pass `now=self.now()` (both planned).

**4. [Rule 2 - Missing critical] Direct tests for the new port surface**
- Added `UsageSource` method-set and `UsageFormatError` message tests to tests/test_architecture.py, and `Task.not_before` default/naive-rejection tests to tests/test_models.py (not listed in the plan).

## Debt

- Filed `docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md` (nice): the `>=` per-task budget comparison exists in `lifecycle._pause_reason` and in `health.is_over_task_budget` because lifecycle may not import health. Trigger: plan 03-11 wiring.
- Resolved: `2026-11-06-run-failed-redispatch-gap`, `2026-11-09-stage-events-carry-no-run-id` (moved to `docs/tech_debt/resolved/`, INDEX rows moved).

## Known Stubs

None. `Tick` does not emit `RunFailed`, `BudgetExceeded` or PR events yet: that wiring is plans 03-09 and 03-11 by design, and nothing in this plan renders a placeholder.

## TDD Gate Compliance

RED was observed (failing run before each implementation) but not committed separately: the orchestrator forbids `--no-verify` and the hook runs `make verify`. Git history has three `feat(03-02)` commits and no `test(03-02)` commit. WARNING per gate rules: RED gate commit missing for all three tasks.

## Notes for Plan 03-14 (L24)

- L22 amendment: `RunFailed` no longer keeps the running state; it goes to `queued` with `not_before` (D-03).
- Dry-run (`plan_tick`) calls `decide_dispatches` with `is_day_over_budget` at its default `False`: dry-run does not read usage.

## Threat Flags

None. No new network endpoint, auth path or file access. Threat register T-03-02-01 (reject loop) and -02/-03 (unbounded re-dispatch, replayed events) are mitigated by `pr_event`'s unchanged-state guard, the attempt cap and the run-id check, all table-tested.

## Self-Check: PASSED

- Files: src/code_factory/health.py, tests/test_health.py, docs/tech_debt/resolved/2026-11-06-run-failed-redispatch-gap.md, docs/tech_debt/resolved/2026-11-09-stage-events-carry-no-run-id.md, docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md found.
- Commits: b76573b, e707b03, 55c2100 found in git log.
- `make verify` passed before each commit (pre-commit hook), final 1121 tests.
