# Crash re-attach of run_e2e ends as RunFailed instead of the cannot-start path

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/tick.py:871 (`_reattach`)
- docs/architecture/decision_log.md (L48 Residuals)

## Context
On a crash re-attach, `_reattach` reads the e2e declaration (`_e2e_declaration`) before the exit-file guard, and a failure to read it or a missing suite is applied as `RunFailed`. A first dispatch routes the same errors through `prepare` to the cannot-start path (queued, backoff, `last_error`). L48 lists this as a known residual.

## Why it matters
The same setup error is counted as a stage failure after a crash and as a setup retry otherwise; a run whose exit file already exists is blocked by a declaration read it does not need.

## Next step
Check the exit file first, then route declaration and suite errors in `_reattach` to the cannot-start path; add a tick test for each, and drop the residual from L48.
