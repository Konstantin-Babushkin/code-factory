# Manager applies a verdict before it records the decision

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: Task 10 (L49 residuals)
Related files:
- src/code_factory/manager_run.py (`_conclude`, `_apply`, `_append_decision`)
- src/code_factory/manager_store.py (`append_record`)

## Context
`ManagerRunner._conclude` calls `Operations.approve|reject|answer` first and appends the
`DecisionRecord` after. A crash between the two leaves the task moved on and the journal
showing `manager approve`, with no decision in `manager/decisions.jsonl`. The next run's sweep
finds the unreleased run, sees the task has moved on and records the verdict as not applied
(`recorded after the task moved on`). So the record exists but says `is_applied: false` for a
verdict that was applied.

## Why it matters
The decision log is the audit trail and feeds `manager report` and the per-stage turn cap. A
wrong `is_applied` makes the log disagree with the journal, and the turn cap counts one applied
turn too few.

## Next step
Record the intent before applying, or have the sweep compare the journal entry (reason
starting `manager `) with the record and mark it applied. Add a test that crashes between the
apply and the record.
