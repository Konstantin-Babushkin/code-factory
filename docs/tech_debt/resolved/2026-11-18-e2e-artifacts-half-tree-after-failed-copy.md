# A failed evidence copy leaves a half tree in e2e_artifacts

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/stages/command.py:231 (`_copy_evidence`)

## Context
`_copy_evidence` removes the old `e2e_artifacts/` folder and runs `copytree` straight into it. When the copy raises `OSError` the failure is logged and the run continues, but the partial tree stays in the run folder as if it were complete.

## Why it matters
A reviewer reads incomplete traces and screenshots as the full evidence of the run.

## Next step
Copy into a temporary sibling directory and rename it over `e2e_artifacts/` only after the copy succeeds; remove the temp dir on failure; test with a failing copy.
