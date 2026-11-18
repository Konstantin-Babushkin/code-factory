# A corrupt start-failure file makes a manager decision fail on every run, unbounded

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: commit "fix(manager): close decisions that cannot get a human outcome and type the soul read errors"
Date: 2026-11-18
Source: final-fix-wave re-review of the manager agent
Related files:
- src/code_factory/manager_run.py (`_start_failed`, `_advance_isolated`)
- src/code_factory/manager_store.py (`read_start_failure`)

## Context
`_start_failed` persists an attempt count and last error in `start.json` so a failing start escalates
after `MAX_START_ATTEMPTS`. If that file is corrupt, `read_start_failure` raises a typed store error
from inside the failure handler. `_advance_isolated` catches it and logs an exception, but nothing counts
it, so the same task logs an exception on every run and never escalates.

## Why it matters
It is the one remaining path where a manager decision can retry without a bound (AGENTS.md: bounded
retries with persisted attempt count and last error, no zombie loops). It needs a corrupt file in the
manager store, so it is rare, but the task is then silent apart from log noise.

## Next step
Treat an unreadable `start.json` as exhausted: record a forced escalate decision naming the file, then
move on. Add a test with a corrupt `start.json`.
