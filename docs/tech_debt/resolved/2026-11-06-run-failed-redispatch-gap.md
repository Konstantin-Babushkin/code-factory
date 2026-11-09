# Crashed run with attempts left is never re-dispatched

Severity: must
Status: resolved
Resolved in: plan 03-02 commit "feat(03-02): route failed runs to queued with a backoff end"
Date: 2026-11-06
Source: review of plan 01-02 before landing wave 2
Related files:
- src/code_factory/lifecycle.py (`_run_failed`, `_dispatch`, `decide_dispatches`)

## Context
v0 section 6: "any running + run crashed / stalled, attempts left -> same state,
re-dispatch after backoff". `_run_failed` keeps the running state, bumps
`attempt` and clears `run`. But `_dispatch` only accepts `queued` and
`approved`, and `decide_dispatches` only treats those two states as
candidates; a running-state task with `run=None` is skipped as `running` and
still counts against `max_running` and its stage cap.

## Why it matters
Once the real tick fires `RunFailed`, the task sits in a running state forever
holding a slot: a zombie, the exact failure mode the retry rule exists to avoid.
No impact in M1 (only operator events fire).

## Next step
Revisit when Phase 3 builds the real tick: make a running state with no lease
(and backoff elapsed) a dispatch candidate for its own stage, allow `Dispatch`
from it, and add table/dispatch rows for it.

## Resolution
D-03: `RunFailed` with attempts left moves the task to `queued` at the same stage with `not_before` set; `Dispatch` stays queued-only, so a running task without a lease cannot exist.
