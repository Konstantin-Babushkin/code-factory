# An unclassified exception in a tick step is logged but never counted

Severity: must
Effort: high
Status: resolved
Resolved in: T-0046 commit "fix(tick): count an unclassified step crash on a live run as a run failure"
Date: 2026-11-10
Source: residual of plan 03-16 (per-task isolation writes no state)
Related files:
- src/code_factory/tick.py (`_isolated`)

## Context
Plan 03-16 isolates reconcile, the PR gate and dispatch per task: an unexpected exception logs `task step failed` with a traceback and writes nothing. The same task therefore logs the same error on every tick, no attempt is counted, no `last_error` is set and no alert fires, and a RUNNING task keeps its running slot.

## Why it matters
The failure is bounded for the other tasks but unbounded for this one, which breaks the "bounded retries persisted on the task" rule. A RUNNING task that always raises can hold a WIP slot forever.

## Next step
Classify the next real offender into `PERMANENT_RUN_ERRORS`, or reload the task in the handler and apply `RunFailed` when it has a live lease. Revisit at the first `task step failed` line seen twice for the same task.
