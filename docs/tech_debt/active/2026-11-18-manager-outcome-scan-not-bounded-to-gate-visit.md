# Manager human outcome scan is not bounded to the gate visit

Severity: nice
Effort: low
Status: active
Date: 2026-11-18
Source: review of the manager spike fixes
Related files:
- src/code_factory/manager_run.py (`human_outcome`)
- tests/test_manager_run.py

## Context
`human_outcome` takes the first human approve or reject at or after `journal_len`. Latent bias: unreachable with today's transitions (thread gates exit only by approve, reject, hold/resume or cancel), but any new exit from a thread gate (checks on a thread gate, an operator rewind) would let a later gate's approve be attributed to the old decision.

## Why it matters
It would silently bias the shadow agreement that the human uses to decide when to switch to autonomous.

## Next step
Stop at the first entry whose `to_status` is not WAITING or HELD and require `from_stage == record.stage`; add table rows for both.
