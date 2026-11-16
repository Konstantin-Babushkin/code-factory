---
phase: quick-261114-8hp
plan: 01
subsystem: tests
tags: [flaky-test, proc, debt]
status: complete
requirements: [T-0037]
key-files:
  modified:
    - tests/test_process.py
    - docs/tech_debt/resolved/2026-11-12-kill-group-test-races-on-proc-read.md
actuals:
  tokens: 400
  tasks: 2
  commits: 1
plan_head_before: 6e77d1d63c9cf3336154e52f67b27505c4dd00f5
plan_head_after: a4475a0
---

# Quick 261114-8hp: is_alive treats a vanished /proc entry as gone

`is_alive` in tests/test_process.py now catches `FileNotFoundError, ProcessLookupError`, so a helper reaped mid-read of `/proc/<pid>/stat` reads as dead instead of raising. The debt item moved from active/ to resolved/ with `Status: resolved` and a `Resolved in:` line. Both landed in commit a4475a0.

## Verification
- Patched ProcessLookupError: `False`. Patched FileNotFoundError: `False`. Unpatched `is_alive(1)`: `True`.
- `pytest tests/test_process.py -q`: 42 passed.
- `make verify`: `2644 passed, 6 deselected in 383.56s`, exit 0.

## Deviations from Plan

**1. [Rule 3 - Blocking] Dropped parentheses in the except tuple.**
- **Issue:** `ruff format --check` (part of `make verify`) rejects `except (A, B):` and wants the PEP 758 form `except A, B:`.
- **Fix:** Ran `ruff format` on the file. Same semantics on Python 3.14, and src/ already uses this style (clients/t3.py, stages/agent_run.py). The diff is still one line changed.
- **Files modified:** tests/test_process.py
- **Commit:** a4475a0

## Known Stubs
None.

## Self-Check: PASSED
