# The evidence copy runs synchronously in poll and repeats on every replayed poll

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/stages/command.py:136 (`poll`)
- src/code_factory/stages/command.py:183 (`_keep_e2e_artifacts`)

## Context
When the exit file exists, `poll` copies the artifacts directory before it returns `Finished`. A large Playwright tree blocks the tick, and a poll replayed after a crash copies it again (remove and recopy).

## Why it matters
A tick can stall on big traces; replay re-does the work and can race with a reader of the previous copy. The `poll-time-side-effects-not-replay-safe` debt covers the general case.

## Next step
Decide where the copy belongs (inside the wrapper script after the suite, or once behind a marker file in the run folder) and log it as a decision before changing it.
