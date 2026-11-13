# A settle is replaced when the next stage dispatches in the same tick

Severity: must
Effort: high
Status: resolved
Resolved in: commit "fix(tick): send a pending settle before the next transition replaces it" (T-0009); flush-before-replace, the spec order, so no new decision
Date: 2026-11-12
Source: T-0009 step 6 (found while writing tests/test_tick_thread_status.py)
Related files:
- src/code_factory/task_store.py (`queue_thread_update`: a newer entry replaces an older one)
- src/code_factory/tick.py (`_commit`, `_flush_thread_updates`)

## Context
The outbox keeps one entry per task and the tick drains it once, at the end of the run. A
stage that passes queues SETTLE; when the next stage dispatches in the same tick, its
Start transition queues an entry with no organize action and replaces the SETTLE (only
ARCHIVE is sticky). The default pipeline hits this on most transitions
(implement to run_checks to ai_review), so the main thread is renamed each time but
rarely settled. The spec's per-transition hook sent the settle immediately, before the
next dispatch sent its message, and relied on the later send to unsettle the thread.

## Why it matters
The operator's T3 list shows an idle main thread as unsettled during agentless stages
and verifier runs, which is the case L29's settle was added for. Keeping the SETTLE and
sending it at the end of the tick would settle a thread that is already busy with the
next turn, so the fix needs a decision, not a one-line change.

## Next step
Decide the order: either flush the outbox before each dispatch send (so settle precedes
the send, as in the spec), or keep the older SETTLE and skip it when the new entry's
stage starts an agent turn on the main thread. Log the choice as a decision (L29
amendment), then change `queue_thread_update` or the flush order.
