---
phase: 03-full-tick
plan: 10
subsystem: operator-commands
tags: [cli, lifecycle, operations, estop, feedback]
requires:
  - phase: 03-full-tick
    provides: "03-07 store methods append_answers, write_feedback, request_stop, clear_stop"
provides:
  - "code-factory answer <id> --file: appends answers.md, writes feedback, requeues a blocked task"
  - "code-factory retry <id>: failed task back to its failed stage with counters reset (option-b)"
  - "code-factory stop / start: STOP sentinel commands without config load or tick lock"
  - "reject notes feed feedback/<on_reject target>.md"
affects: [03-11, 03-14]
tech-stack:
  added: []
  patterns:
    - "_steer(..., writes=) callback: act half runs only after the pure transition succeeded, before save"
key-files:
  created: []
  modified:
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - src/code_factory/lifecycle.py
    - tests/test_operator_commands.py
    - tests/test_lifecycle.py
key-decisions:
  - "Task 1 checkpoint resolved by the operator: option-b, 'Failed stage, counters reset'. _retry keeps task.stage; log as L24 in plan 03-14, which closes the STATE.md retry item"
requirements-completed: [OPS-11, OPS-12, TICK-01]
status: complete
duration: 25min
completed: 2026-11-09
actuals:
  tokens: 14000
  tasks: 3
  commits: 1
---

# Phase 3 Plan 10: Operator commands Summary

answer, retry, stop and start wired into the CLI; reject notes now reach the rerun stage's `$feedback`; retry targets the failed stage (option-b).

## Task 1 decision

Resolved by the human operator before this run: **option-b — "Failed stage, counters reset"**. `lifecycle._retry` now keeps `task.stage` instead of jumping to the first stage; `stage_attempts` `{}`, `attempt` 0, no lease, no `last_error`, no `not_before`. Table rows and the cap/retry scenario test updated. No code commit of its own. Plan 03-14 logs it in L24 and closes the STATE.md retry item (not touched here).

## What changed

- `operations.py`: `EmptyAnswerError`, `answer`, `retry`, `stop`, `start`; `_steer` takes `writes(old, new, at)` instead of `notes`; reject writes brief notes plus `feedback/<new.stage>.md`; `utc_stamp` helper.
- `cli.py`: `answer --file`, `retry`, `stop`, `start` and handlers. `stop`/`start` construct no config and take no lock.
- `lifecycle.py`: `_retry` per option-b (no longer takes the pipeline).
- Tests: 25 new operator tests (answer, reject feedback, retry edges, stop/start edges), lifecycle rows updated.

## Deviations from Plan

**1. [Rule 3 - Blocking] Single commit instead of RED/GREEN/task split**
- The plan's RED policy needs `--no-verify`; the orchestrator forbids it and pre-commit runs `make verify`, which fails on RED. Same approach as 03-05: tests and implementation land in one commit. RED was run and confirmed failing (27 failures) before implementation.
- Tasks 2 and 3 share `operations.py` and `cli.py`, so they were committed together.
- **Commit:** d469064

No other deviations.

## Verification

`make verify`: 1422 passed, 4 deselected (lint, mypy, import-linter, marker scan, pytest all passed; pre-commit re-ran it on commit).

## Known Stubs

None.

## Threat Flags

None. `stop`/`start` add no network surface; answer text goes through the same `$feedback` path as reject notes (redaction in 03-09).

## Tech debt / ideas filed

None.

## Self-Check: PASSED

- src/code_factory/operations.py `def answer`, `def retry`: found
- cli.py `"answer": handle_answer`, `"retry": handle_retry`, `"stop": handle_stop`, `"start": handle_start`: found
- commit d469064: found
