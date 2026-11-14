---
phase: quick-261113-8mq
plan: 01
subsystem: debt-feeder
tags: [debt-feeder, failure-brake, task-store]
status: complete
requirements: [T-0021]
key-files:
  modified:
    - src/code_factory/debt_feeder.py
    - src/code_factory/task_store.py
    - src/code_factory/lifecycle.py
    - tests/test_debt_feeder.py
    - tests/test_task_store.py
    - docs/design/v0.md
    - docs/tech_debt/INDEX.md
  moved:
    - docs/tech_debt/resolved/2026-11-11-debt-feeder-has-no-failure-brake.md
decisions:
  - Brake on failed debt tasks only; blocked, waiting and held keep feeding (human decision at the discuss gate)
  - Failed-status predicate lives in lifecycle.is_failed because the architecture test confines Status names to status.py and lifecycle.py
actuals:
  tasks: 3
  commits: 1
plan_head_before: 8011a7d909bff7e9dff0f07fdb62961a45d8139a
plan_head_after: dde908e
completed: 2026-11-13
---

# Quick 261113-8mq: Debt feeder brakes on a failed debt task

The debt feeder returns before fetch_base and logs `debt feed skipped` naming the lowest failed debt task id while any debt-kind task is failed; an oversized backlog item is warned once across ticks via `<tasks_dir>/debt_skipped.txt`.

## What changed

- debt_feeder.py: pure `failed_debt_task(tasks)` and the brake in `DebtFeeder.feed`, placed after the conveyor-work check and before the unreadable-tasks check. The oversized branch in `_read` warns and records on first sight, then logs at DEBUG.
- task_store.py: `DEBT_SKIPPED_FILE`, `debt_skips()`, `record_debt_skip()` (atomic write, sorted, no duplicates).
- lifecycle.py: `is_failed(task)`.
- Tests: brake (one-failed, lowest-id-named), cancel releases, waiting/held/blocked keep feeding, warned once across ticks, store round trip. The finished-path test no longer parametrizes FAILED (covered by the brake test).
- Docs: design tree line for `debt_skipped.txt`; debt item resolved and moved, INDEX row moved to Resolved.

## Deviations from Plan

**1. [Rule 3 - Blocking] Status check moved into lifecycle**
- **Found during:** Task 3, first `make verify` run
- **Issue:** tests/test_architecture.py forbids naming a Status member outside status.py and lifecycle.py; `debt_feeder.py` using `Status.FAILED` failed it.
- **Fix:** added `lifecycle.is_failed(task)`; `failed_debt_task` calls it and debt_feeder no longer imports Status.
- **Files modified:** src/code_factory/lifecycle.py, src/code_factory/debt_feeder.py
- **Commit:** dde908e

**2. [Plan gate precondition] Formatted .code-factory/T-0021/plan.md**
- The file was byte-identical to the canonical store copy (cmp exit 0) and was the only file flagged by the format check; formatted as authorized. It stays untracked.

## Known Stubs

None.

## Threat Flags

None.

## Verification

- `make verify`: 2445 passed, 6 deselected, exit=0
- Checks 1-4 passed as `2 passed`, `1 passed`, `2 passed`, `1 passed`; check 5 grep printed 1; check 6 printed 1 and 1.
- No new debt item filed.

## Self-Check: PASSED

Commit dde908e exists on branch cf/T-0021-2026-11-11-debt-feeder-has-no-failure-br; all listed files present.
