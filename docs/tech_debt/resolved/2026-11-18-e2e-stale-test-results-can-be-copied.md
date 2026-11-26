# Stale test-results from a previous attempt can be copied as evidence

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/stages/command.py:231 (`_copy_evidence`)
- src/code_factory/models.py:245 (`e2e_artifacts_dir`)

## Context
The runner copies whatever is under `target.e2e_artifacts_dir` after the suite. A suite that does not wipe its output directory leaves files from an earlier attempt in the worktree, and they are copied into the new run as if they were its evidence.

## Why it matters
Evidence of a passing run can be traces of an earlier failing one, or the reverse.

## Next step
Decide between clearing the directory before the suite (destructive in the worktree), copying only files newer than the run start, or documenting that the suite must wipe it; log the choice.
