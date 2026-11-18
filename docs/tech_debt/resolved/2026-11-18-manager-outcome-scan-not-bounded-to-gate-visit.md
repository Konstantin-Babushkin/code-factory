# Manager human outcome scan is not bounded to the gate visit

Severity: nice
Effort: low
Status: resolved
Resolved in: commit "fix(manager): keep one decision per gate visit and count applied decisions"
Date: 2026-11-18
Source: review of the manager spike fixes
Related files:
- src/code_factory/manager_run.py (`human_outcome`)
- tests/test_manager_run.py

## Context
`human_outcome` took the first human approve or reject at or after `journal_len`. It was reachable through hold and resume: the resume keyed a second decision on the same gate, and both decisions scanned forward to the same human click, so `manager report` counted the gate twice. Fixed by keying the decision on the gate visit (a resume keeps the visit) and by stopping the scan at the first entry that leaves the gate (`lifecycle.stays_at_gate`), requiring `from_stage == record.stage`.

## Why it matters
It would silently bias the shadow agreement that the human uses to decide when to switch to autonomous.

## Next step
Stop at the first entry whose `to_status` is not WAITING or HELD and require `from_stage == record.stage`; add table rows for both.
