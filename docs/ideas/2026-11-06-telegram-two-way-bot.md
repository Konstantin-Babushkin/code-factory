# Two-way Telegram bot as a second operator entry point

Date: 2026-11-06
Source: design discussion on operator intervention and alerts (L11)
Related files:
- docs/design/v0.md §8 (operator intervention), §10 (operator CLI), §13 (`operations.py`)
- docs/architecture/decision_log.md L03, L11

## Context
v0 Telegram is one-way: alerts with links to the T3 thread and the draft PR;
the operator acts through the CLI, T3 or GitHub. The operator wants to act from
the phone: approve/reject a spec, retry/cancel a failed task, answer a blocked
question, and send free text into a task thread.

## Why it matters
Shorter loop for the two human gates (spec approval, blocked questions) when
away from the desk — the gates are where tasks wait longest.

## Next step
Revisit after M4. Shape that keeps it cheap and safe:
- The bot calls the same typed `operations.py` commands as the CLI; no own
  logic, task state still has one writer (L03).
- Inline buttons under alerts: Approve / Reject (+ notes) / Retry / Cancel /
  Hold. Reply to a `blocked` alert = `answer`.
- Free text to a thread = `t3 thread send <thread> "<text>"`, same steer-HOW,
  change-WHAT-via-reject rule as in T3.
- Long polling from inside the container (no inbound port); accept updates
  only from the configured `chat_id`; confirm destructive actions; log every
  command to the task journal with source `telegram`.
