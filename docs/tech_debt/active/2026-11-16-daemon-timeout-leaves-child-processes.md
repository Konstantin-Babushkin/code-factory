# Daemon job timeout leaves forked child processes running

Severity: blocker
Effort: high
Status: active
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/process.py:106
- src/code_factory/daemon.py:42
- src/code_factory/cli.py:788
- tests/test_process.py:430

## Context
`run_attached` uses `subprocess.run(..., timeout=...)`. On timeout Python kills only the direct child. A shell job that forked `sleep 30` left that helper alive after `ProcessTimeoutError`; the audit reproduced it and killed the helper afterward. The daemon and watchdog use this function to time out `tick` and `watchdog`. The existing timeout test runs `exec sleep`, which replaces the direct child and cannot expose the orphan.

## Why it matters
A timed-out tick can leave Git, agent, or other helper work running while the daemon schedules another tick. Side effects can overlap retries, violating the replay-safety guarantee and potentially repeating paid or publishing operations.

## Next step
Add a forked-helper timeout regression test. Supervise the whole job lifetime, including helpers that start separate process groups, and do not schedule a replacement until the old job's side effects are stopped or reconciled.
