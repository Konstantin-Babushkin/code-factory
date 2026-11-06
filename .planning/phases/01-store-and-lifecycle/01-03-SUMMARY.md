---
phase: 01-store-and-lifecycle
plan: 03
subsystem: store
tags: [atomic-write, journal, flock, load-errors, cli]
requires: [01-01]
provides:
  - TaskStore.save_transition, append_brief_notes, tick_lock, load_task, read_journal, read_artifacts
  - per-task TaskLoadError reporting in load_tasks and status
  - LockHeldError, TaskNotFoundError, TaskUnreadableError, TaskArtifacts
  - complete init/add/status (add --brief, --priority, --gate)
affects: [01-04 operator commands]
status: complete
actuals:
  tokens: 14000
  tasks: 3
  commits: 6
key-files:
  created:
    - tests/test_task_store.py
    - docs/tech_debt/active/2026-11-06-task-store-crash-windows.md
  modified:
    - src/code_factory/task_store.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - tests/test_cli.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "D-08 write order implemented and marked with ponytail: comment; crash windows filed as nice-severity debt"
requirements-completed: [STORE-01, STORE-02, STORE-03, STORE-04, STORE-05, OPS-01, OPS-02, OPS-03]
---

# Phase 1 Plan 03: Task store hardening Summary

Atomic task.yaml writes with exactly one fsynced journal line, a non-blocking flock tick lock, per-task load errors visible in `status`, typed task reads, and the full init/add/status surface with `--brief`, `--priority` and `--gate`.

## Commits

| Commit | Subject |
|--------|---------|
| c3a02f2 | test(01-03): add failing atomic write, journal and lock tests (RED, --no-verify) |
| 9754d82 | feat(01-03): add atomic state change, journal append and tick lock |
| 002dd71 | test(01-03): add failing load error and lookup tests (RED, --no-verify) |
| 18b693d | feat(01-03): report per-task load errors and add task reads |
| ef62ef3 | test(01-03): add failing init/add/status edge tests (RED, --no-verify) |
| b6f38a5 | feat(01-03): complete init, add and status commands |

## Accomplishments

- save_transition: atomic temp+fsync+replace of task.yaml, then one journal line; interrupted rename leaves old bytes, no temp file, no journal line.
- tick_lock: `flock(LOCK_EX | LOCK_NB)` on `.tick.lock`; second holder gets LockHeldError; `initialize` pre-creates the empty lock file.
- load_tasks: bad YAML, schema violation, missing file, id/dir mismatch and python tags become TaskLoadError for that task only; the file is never touched.
- Task ids validated against `T-\d{4,}` before any path join.
- add takes the lock around id allocation and creation; missing store fails before any lock file is opened.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Lint/type constraints in tests and cli**
- Monkeypatching uses `unittest.mock.Mock(side_effect=...)` instead of local raising functions (ruff ARG001/TRY003).
- `positive_int` raises `ValueError(text)` and lets argparse format the usage error (ruff TRY003).
- Tests import `from factories import ...` (the layout test_models.py already uses), not `tests.factories`.
- `run_cli` test helper now converts argparse `SystemExit` into an exit code, so usage errors (exit 2) are assertable. The tracer test is unchanged.

### Process notes

- read_journal and TaskNotFoundError/TaskUnreadableError were needed by Task 1 tests/GREEN, so they landed in Task 1's GREEN commit; Task 2's `test_read_journal_returns_entries_in_order` and the lookup helpers therefore were not RED on their own. The other Task 2 and Task 3 tests that were RED failed as expected.
- Several config-error and slug tests (Task 2/3) already passed in RED because 01-01 implemented them; they stay as regression coverage.
- Worktree branch is `agent/m1-store` (slash form); the executor's `agent-*` allow-list regex does not match it. The operator named this branch explicitly, so work proceeded on it. Not a protected ref.

## Known Stubs

None.

## Threat Flags

None. T-01-01/02/03/10/11/12 mitigated and covered by tests; T-01-13 accepted per plan.

## Debt filed

- `docs/tech_debt/active/2026-11-06-task-store-crash-windows.md` (nice) plus INDEX row.

## Self-Check: PASSED

Commits c3a02f2, 9754d82, 002dd71, 18b693d, ef62ef3, b6f38a5 present; files created exist.
