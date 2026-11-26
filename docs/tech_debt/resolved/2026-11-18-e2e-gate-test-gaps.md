# e2e gate test gaps found in the final review

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- tests/test_e2e_decision.py
- tests/test_git_client.py
- tests/test_stage_command.py
- tests/test_tick_e2e.py

## Context
Not covered: a spec with tests and a waiver together gives Waived in the runner (hand-edited spec); several declared tests where only some are untouched; a newline in a changed file name; `changed_files` independent of the user's `diff.renames=false`; no direct assertion on `SINGLE_RUN_WRAPPER_SCRIPT`; the pinned pre-e2e pipeline test never ticks a task from `run_checks` to `ai_review`.

## Why it matters
These are the edges where the declared-versus-changed comparison and the single-run wrapper can regress silently.

## Next step
Add one focused test per case next to the existing tests for the same unit.
