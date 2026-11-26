# Manager run timeout keeps running during a usage pause or STOP

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: review of the manager STOP / usage pause / day budget fix (Task 2)
Related files:
- src/code_factory/manager_run.py (`poll_step`)

## Context
`poll_step` fails a run once `now - run.started_at` exceeds `manager.timeout_minutes`, wall-clock. While STOP is present the sweep does not run at all, and under a usage pause or exhausted day budget the manager is held, so the run's thread may sit idle for a long time.

## Why it matters
A pause or STOP longer than the timeout makes the sweep escalate every existing run as "timed out" the moment it resumes, although the manager was never allowed to work on it.

## Next step
Measure the timeout from the last time the manager was allowed to poll, or pause the clock under a hold.
