---
phase: 04-watchdog-alerts-and-debt-feeder
plan: 02
subsystem: watchdog-checks
tags: [watchdog, run_tick, health, day-spend, t3-ping, disk, import-linter]
status: complete

requires:
  - phase: 04-watchdog-alerts-and-debt-feeder
    provides: alerts.deliver, watchdog shell and StoreView, tick_silent, LOG_FIELDS (plan 04-01)
  - phase: 03-tick-lifecycle
    provides: health.run_health and budget predicates, lifecycle predicates, tick lock
provides:
  - all nine L19 checks over a read-only snapshot, actions alert and run_tick only
  - run_tick runbook: tick child once, re-check, alert what survived (token-free child env)
  - process.run_attached (inherited stdio, timeout kill, typed errors)
  - day_spend.json written by tick, read by the watchdog
  - AgentIDE.ping backed by the recorded t3 thread list call
  - tick config block (every_minutes, timeout_minutes)
affects: [04-03 debt feeder (is_conveyor_work), 04-04 daemon (tick.every_minutes, timeout), 04-05 L26 and docs]

actuals:
  tokens: 60000
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "check = pure function over WatchdogSnapshot returning Finding list; shell gathers inputs and probes"
    - "a finding whose action is run_tick is held back until one tick child ran, then it escalates to an alert"
    - "outages without an episode id are keyed by UTC day (t3_unreachable, disk_low)"

key-files:
  created: []
  modified:
    - src/code_factory/models.py
    - src/code_factory/process.py
    - src/code_factory/lifecycle.py
    - src/code_factory/task_store.py
    - src/code_factory/tick.py
    - src/code_factory/ports.py
    - src/code_factory/clients/t3.py
    - src/code_factory/watchdog_checks.py
    - src/code_factory/watchdog.py
    - src/code_factory/cli.py
    - tests/fakes.py
    - tests/factories.py
    - tests/test_process.py
    - tests/test_models.py
    - tests/test_lifecycle.py
    - tests/test_task_store.py
    - tests/test_tick_budget.py
    - tests/test_t3_client.py
    - tests/test_ports_contract.py
    - tests/test_smoke_t3.py
    - tests/test_watchdog_checks.py
    - tests/test_watchdog.py
    - tests/test_architecture.py
    - docs/design/v0.md

key-decisions:
  - "run_stalled has no threshold of its own: it calls health.run_health (D-09, SC4)"
  - "wip count lives once in lifecycle.tasks_at_review_gate, shared by decide_dispatches and wip_over_cap"
  - "budget checks call only health.is_over_day_budget / is_over_task_budget; no third copy of the compare"
  - "tick writes day_spend.json {day, usd} right after its spend snapshot; the watchdog ignores another UTC day's figure"
  - "the tick child never gets TELEGRAM_BOT_TOKEN (without_alert_token), bounded by tick.timeout_minutes"

requirements-completed: [WATCH-01, ALERT-01, SECRET-01]

duration: 3 task commits, one executor
completed: 2026-11-10
---

# Phase 4 Plan 02: Watchdog Checks and run_tick Summary

The watchdog now runs all nine checks (run_stalled with a `run_tick` action, stuck_in_state, retry_loop, wip_over_cap, budget_breach, t3_unreachable, thread_missing, disk_low plus tick_silent), kicks `code-factory tick` once for a stalled run, re-checks, and alerts what tick did not fix, without writing a task file.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 tracer | 50fd67e | run_stalled via health, `run_tick` once then re-check and escalate, `run_attached`, `tick:` config, token-free child env, store-unchanged cli test |
| 2 | 2ae6fce | stuck_in_state, retry_loop, wip_over_cap, budget_breach, `day_spend.json` written by tick, `tasks_at_review_gate`, `is_conveyor_work` |
| 3 | f16f842 | `AgentIDE.ping`, t3_unreachable, thread_missing, disk_low, real disk and t3 wiring, smoke test |

## Verification

- `make verify` after task 1: 1737 passed, 5 deselected.
- After task 2: 1795 passed, 5 deselected.
- After task 3: 1826 passed, 6 deselected (the new live-ping smoke test is deselected; run it with `make smoke`). lint-imports: 12 kept, 0 broken. The pre-commit hook re-ran `make verify` on all three commits.
- Tracer / ROADMAP SC2: `tests/test_watchdog.py::test_tracer_watchdog_runs_tick_once_and_leaves_the_store_unchanged` puts a stub `code-factory` on PATH, runs the real `run_tick` composition with `TELEGRAM_BOT_TOKEN=secret-token` in environ, and asserts the stub saw `--tasks-dir <dir> tick` and no token, and that only `alerts.jsonl` changed.
- Boundary cases at threshold - 1 / threshold / threshold + 1 for run_stalled, stuck_in_state, retry_loop, wip_over_cap, both budgets and disk_low.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `TickRun.is_clean` property and log message `watchdog tick finished`** (task 1)
- **Issue:** the plan names the log fields (`action`, `exit_code`/`reason`) but not the message or how the info/error level is picked.
- **Fix:** `TickRun.is_clean` (exit 0, no error) picks info vs error. **Commit:** 50fd67e

**2. [Rule 3 - Blocking] `FakeTickRunner` in tests/fakes.py; `watchdog_collaborators` takes run_tick, ide, free_disk_mb** (tasks 1 and 3)
- **Issue:** `WatchdogCollaborators` grew required fields, so the shared test factory needed defaults.
- **Fix:** defaults are a no-op tick runner, an empty `FakeAgentIDE` and a probe reporting 10**6 MiB. **Commits:** 50fd67e, f16f842

**3. [Rule 3 - Blocking] Existing tests that used the real default collaborators now need `offline()`** (task 3)
- **Issue:** with `ide` and `free_disk_mb` wired for real, a test using `default_watchdog_collaborators({})` ran the real `t3` and a disk probe on a missing checkout and saw extra findings.
- **Fix:** `offline()` helper in tests/test_watchdog.py swaps in `FakeAgentIDE` and a fake disk probe. **Commit:** f16f842

**4. [Rule 2 - Missing critical] A `t3 show` outage mid-probe keeps the threads already found missing** (task 3)
- **Issue:** the plan says "mark unreachable and stop probing"; dropping earlier missing-thread results would hide real findings.
- **Fix:** `_missing_threads` returns what it found plus the outage detail. **Commit:** f16f842

No other deviations. `LOG_FIELDS` already carried `path`; no change was needed.

## Assumptions Surfaced (operator may overrule)

All taken from the plan, unchanged:

- `stuck_in_state` covers queued and running tasks only; waiting, blocked, failed alert on entry (04-01), held is the operator's park.
- `retry_loop` is a backstop for a not-finished, not-failed task with a stage at `max_attempts_per_stage`.
- Per-task `budget_breach` skips failed tasks, because they already alert as failed.
- `t3_unreachable` and `disk_low` are keyed by UTC day: one message per day while the outage lasts. `wip_over_cap` is keyed by the sorted task ids at the gate.
- `tick.every_minutes` (2) is read by the daemon in plan 04-04; `tick.timeout_minutes` (30) bounds every tick child.
- The T3 probe is `t3 thread list --project=<checkout> --json`. Verified offline against recorded fixtures only. The live call is checked by `tests/test_smoke_t3.py::test_ping_reaches_the_container_server`, which the operator runs with `make smoke` (plan 04-05).
- A timed-out tick child is killed as a direct child only; grandchildren run on until their own client timeouts (existing debt `2026-11-09-process-timeout-kills-only-child`).

New choice made here: the shell skips the T3 probe with an info log `t3 probe skipped` when `target.checkout` is unset, and the disk check then covers only the task store.

## Tech debt

Filed: none. Resolved: none. Debt `2026-11-09-budget-limit-compare-lives-twice` was checked: the watchdog adds no third copy, so the entry stays as filed.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-04-02-01 is covered by the tracer test (the child sees no token), T-04-02-02 by the fixed argv tuple, T-04-02-03 by `run_attached` timeout plus `test_a_missing_tick_program_is_logged_at_error_and_the_stall_is_still_alerted` and the process timeout test, T-04-02-04 by the store-unchanged test, T-04-02-05 by the malformed `day_spend.json` tests.

## Self-Check: PASSED

Verified present: watchdog_checks.py (nine checks), watchdog.py, process.py (`run_attached`), task_store.py (`DAY_SPEND_FILE`), clients/t3.py (`ping`), tests for each; commits 50fd67e, 2ae6fce, f16f842 in `git log`.
