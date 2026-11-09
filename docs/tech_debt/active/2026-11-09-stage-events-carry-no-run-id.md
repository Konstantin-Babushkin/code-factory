# StageDone and RunFailed carry no run id

Severity: must
Status: active
Date: 2026-11-09
Source: phase 1 code review WR-02 (`.planning/phases/01-lifecycle-rewrite/01-REVIEW.md`), confirmed by the phase verifier
Related files:
- src/code_factory/lifecycle.py:226-262 (`_stage_done`, `_run_failed`)

## Context
Both events are legal whenever status is `RUNNING`, with no check of which run they belong to. `RunFailed` leaves the task `RUNNING` with `run=None`, so a replayed or late `RunFailed` double-counts a failure, and a late `StageDone` from an old run can apply to a relaunched one.

## Why it matters
Violates the project invariant that re-running `tick` after a crash must not lose or double-apply a result. Phase 3 owns RunLease and replay safety, so the contract (`run_id` on both events, compared to `task.run`) must land with it.

## Next step
Decide at Phase 3 planning: add `run_id: str` to both events and reject mismatches via `_illegal`, with a replay table test. Revisit when Phase 3 is discussed; do not ship the full tick without it.
