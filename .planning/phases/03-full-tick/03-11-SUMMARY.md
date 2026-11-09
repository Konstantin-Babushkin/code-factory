---
phase: 03-full-tick
plan: 11
subsystem: tick
tags: [tick, estop, gsd-pin, pr-gate, budgets, cost, last-tick-at, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "pr_event / waiting_at_pr_gate / BudgetExceeded / DecisionReason budget reasons (03-02), ClaudeUsageReader and GsdInstall (03-05), store STOP and last_tick_at helpers (03-07), tick reconcile and dispatch (03-09), operator stop/start (03-10)"
provides:
  - "Tick.run order: STOP -> config -> gsd pin -> lock -> load -> log unreadable -> spend snapshot -> reconcile -> publish gates -> STOP re-check -> decide -> budget failures -> dispatch -> last_tick_at"
  - "tick.TickRefusedError, GsdVersionMismatchError, CostUnknownError; TickReport.is_stopped; Collaborators.usage and gsd_version"
  - "Tick._check_publish_gates: merged -> clean_up then done, closed -> cancel, changes requested -> reject with the D-11 pointer, open -> recorded once"
  - "Tick._spend_snapshot / SpendSnapshot: run and day cost from tokens times configured prices before any state change"
  - "lifecycle.is_finished, lifecycle.UNREADABLE_TASK_STATUS; JournalEntry.cost_usd"
  - "tests: FakeUsageSource, fake_collaborators(usage=, gsd_version=), Rig.usage / Rig.installed_gsd"
affects: [03-12, 03-13, 03-14, 03-15]
actuals:
  tokens: 16500
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "refusals are raised before the first write, so the store stays byte-identical (config, gsd pin, unpriced model, unreadable usage)"
    - "decide with the pure pr_event, then act: side files and cleanup first, then one save_transition"
    - "cost is read once per tick in a snapshot and handed to the run-end event as an argument, not kept on the instance"
key-files:
  created:
    - tests/test_tick_guards.py
    - tests/test_tick_gates.py
    - tests/test_tick_budget.py
    - docs/tech_debt/active/2026-11-09-pr-second-change-request-undetected.md
    - docs/tech_debt/active/2026-11-09-usage-limit-pause-deferred.md
    - docs/tech_debt/active/2026-11-09-tick-module-mixes-render-dispatch-and-gates.md
  modified:
    - src/code_factory/tick.py
    - src/code_factory/cli.py
    - src/code_factory/lifecycle.py
    - src/code_factory/models.py
    - tests/fakes.py
    - tests/factories.py
    - tests/tick_harness.py
    - tests/test_show_and_tick.py
    - tests/test_tick_tracer.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "A malformed task.yaml is never rewritten (STORE-05); it is logged at error level every tick and reported failed by status --json under errors (ASSUMPTION on TICK-10, for L24 in 03-14)"
  - "A merged PR whose task has no worktree or branch finishes without cleanup (logged), a failed cleanup keeps the task waiting and retries next tick"
  - "A task over budget in flight is cancelled and failed before its poll result is read, even if the run just finished"
requirements-completed: [TICK-01, TICK-02, TICK-04, TICK-08, TICK-10]
duration: 50min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 11: Tick guards, PR gate and budgets Summary

**`code-factory tick` now honors STOP before and during a tick, refuses an unsafe start (bad config, gsd pin mismatch, unpriced model, unreadable usage) without touching the store, reports unreadable tasks, follows the PR at the final gate (merge cleans up and finishes, close cancels, change requests reject with a pointer) and enforces per-task and daily budgets from token usage times configured prices.**

## What was built

- **Guards (Task 1):** STOP present -> `tick stopped` log, `last_tick_at` written, no lock, no task change; CLI prints `tick stopped: STOP present`. STOP is re-checked after reconcile and gates: results already saved stay, dispatch logs `dispatch skipped: STOP present`. `gsd_version` pin vs `Collaborators.gsd_version()` is checked before the lock (missing install counts as a mismatch, no pin means no check). Unreadable task dirs are logged each tick as `task unreadable` (`task_id` from the dir name, `reason` = parse error); status shows them `failed`. `last_tick_at` is written at the end of every tick that ran.
- **PR gate (Task 2):** a task waiting at a publish stage with a `pr_url` is polled each tick through `pr_event`. Merged -> `clean_up(checkout, worktree, branch)` first, then done (reason `pr merged`) plus an info line that t3 0.1.7 has no thread archive; a `SourceControlError` keeps the task waiting. Closed -> cancelled. Changes requested -> reject to `on_reject` with `feedback/<stage>.md` = the D-11 pointer. Open -> `pr_state` recorded once. A merge that does not end the pipeline queues the next stage with no cleanup. `CodeHostError` leaves that task alone.
- **Budgets (Task 3):** `_spend_snapshot` reads `usage_for(workdir, sent_at)` for every running task and `usage_since(day_start)` once, prices them with `run_cost_usd`, before any state change. Run-end events (`StageDone`, `RunFailed`) and journal entries carry the run cost. A running task whose cost plus in-flight cost reaches `per_task` is cancelled and fails with `task budget 15.00 USD reached`; a queued one fails the same way without dispatch; a day at `per_day` skips every dispatch (`daily_budget`) while running work continues.
- **CLI:** `default_collaborators` builds `ClaudeUsageReader.from_environ` and `GsdInstall.from_environ(...).installed_version`; `TickRefusedError` and `UsageFormatError` print `code-factory: ...` and exit 1.

## Task Commits

1. **Task 1: stop, refuse and report unreadable tasks in tick** - `c24a2d9`
2. **Task 2: act on PR state at the final gate** - `7c7eeff`
3. **Task 3: enforce budgets from token usage** - `1d2b23e`

## Verification

`make verify`: `1468 passed, 4 deselected` (ruff lint and format, mypy strict, import-linter 9 kept, marker scan clean). New tests: guards 18, gates 14, budget 14.

Mutation checks: disabling the day-budget argument, the in-flight budget check and the cost on `StageDone` makes 4 budget tests fail.

## Deviations from Plan

### Process

**1. RED and GREEN not committed separately.** The plan asks for `--no-verify` RED commits; this run forbids `--no-verify` and the pre-commit hook runs `make verify` (same as 03-05..03-10). Each task's tests were written first and seen failing (collection `ImportError` on the new names), then implementation and tests landed in one commit per task. No `test(03-11)` commits exist. Executed on the main tree, not in a worktree (orchestrator instruction).

### Auto-fixed Issues

**2. [Rule 2 - Missing critical] `JournalEntry.cost_usd` (models.py, not in the plan's file list).** The plan's behavior row says the journal carries `cost_usd`; the model had no field. Added `cost_usd: float | None = None`; old journal lines still parse, new lines of every kind now include `"cost_usd": null`.

**3. [Rule 1 - Bug] Existing "writes nothing" tests broke on the stamp.** Idle ticks now write `last_tick_at`, so byte-identity tests (tracer, dispatch, reconcile, empty store) compared a store that legitimately changed. `without_last_tick` in `tests/factories.py`; `Rig.snapshot()` ignores the stamp. Refusal tests assert the stamp is untouched separately.

**4. [Rule 3 - Blocking] `tests/tick_harness.py` builds `Collaborators` directly** and was not in the plan's file list; it gained `usage` and `installed_gsd`.

### Design notes

- `UsageFormatError` is a plain port error, not a `TickRefusedError`; the CLI catches it with the other client errors. Both refusals log `tick refused` at error level first.
- Run cost is passed as an argument through `_reconcile`, `_check_health`, `_apply_finished` and `_apply_failure` instead of widening `StageContext`.
- `lifecycle.decide_dispatches` checks the day budget before the task budget, so on a day at the limit a queued over-budget task waits (`daily_budget`) and fails on the next tick.
- The TICK-10 reading (failed in status, never rewritten) is the plan's ASSUMPTION; L24 in 03-14 should record it.
- A `retry` of a task whose `cost_usd` is already at `per_task` fails again on the next tick with the budget message; the operator must raise the budget first.

## Known Stubs

None.

## Threat Flags

None. T-03-11-01 is covered by the unpriced-model and unreadable-usage refusals (store byte-identical), T-03-11-02 by cleanup only on a merge that finishes the task (override-pipeline test), T-03-11-03 by the STOP re-check test, T-03-11-04 by the pin tests.

## Debt

- Filed: `2026-11-09-pr-second-change-request-undetected` (must), `2026-11-09-usage-limit-pause-deferred` (must, trigger `first real limit hit`), `2026-11-09-tick-module-mixes-render-dispatch-and-gates` (must; tick.py is now 778 lines, the 03-09 split recommendation was not done because the plan fixes the names in tick.py).

## Notes for later plans

- 03-13/03-14: `last_tick_at` is written in UTC ISO form by `TaskStore.write_last_tick_at`; the Phase 4 watchdog reads it with `read_last_tick_at`.
- 03-14 (L24): record D-13 pricing as shipped (tokens x `factory.yaml` prices, per-run cost on events and journal), the TICK-10 reading, and that dry-run reads no usage.
- `factory.yaml` needs `prices` for every model that appears in the container's Claude transcripts, including interactive sessions, or tick refuses (day usage covers all sessions).

## Self-Check: PASSED
