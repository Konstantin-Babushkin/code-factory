# Rebase settle and poll-time sends are not replay-safe

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md WR-02, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/stages/rebase.py:117-151 (`_settle_turn`)
- src/code_factory/stages/agent.py:270-283 (`_retry_or_abort`)
- src/code_factory/stages/agent_run.py:57-65 (`adopt_latest_run`)

## Context
`_settle_turn` runs `continue_rebase` or `abort_rebase` inside `poll`, and tick commits the lifecycle event afterwards. A crash in between leaves no rebase in progress, so the next poll returns `RunError("rebase no longer in progress")` and counts an attempt for work that succeeded. `_retry_or_abort` and `_settle_idle_turn` call `ide.send` and persist the new `agent_run_id` only after poll returns; after a crash `adopt_latest_run` refuses to adopt (the lease already has a run id), `turn_state` sees `latest_run_id != agent_run_id` and reports not started, and the run stalls until `stall_timeout_minutes`.

## Why it matters
The project invariant says a replayed tick must not lose a result or double-dispatch. These two windows lose a result and burn an attempt.

## Next step
Rebase: when no rebase is in progress, check that `base_sha` is an ancestor of HEAD and report ok instead of an error. Sends: let `adopt_latest_run` adopt a newer `latest_run_id` when `nudged` is set or `rounds` advanced, using the baseline mechanism of `send_turn`. Revisit before the Phase 5 dogfood run.
