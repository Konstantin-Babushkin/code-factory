# Unclassified dispatch and PR-gate crashes retry forever without task state

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/tick.py:470
- src/code_factory/tick.py:514
- tests/test_tick_errors.py:294

## Context
`Tick._isolated` logs an unexpected exception, then `_fail_crashed_run` records a failure only when the reloaded task has a live run lease. A dispatch failure before `Dispatch`, or a PR-gate failure on a waiting task, has no lease and retains unchanged task state. The existing tests assert this behavior; `uv run pytest tests/test_tick_errors.py -k 'crash_while_dispatching_one_task or crash_in_one_pr_gate_check' -q` passed both cases. T-0046 bounded crashes on live runs only, leaving these paths out.

## Why it matters
The same task can hit the same unexpected error on every tick with no persisted attempt count, last error, backoff, or terminal state. A waiting PR may never settle, and a queued task may retry preparation indefinitely.

## Next step
Define a bounded persisted error transition for a task step without a live lease. Preserve the existing no-double-count rule when the step already saved its transition, and test repeated dispatch and PR-gate failures through the cap.
