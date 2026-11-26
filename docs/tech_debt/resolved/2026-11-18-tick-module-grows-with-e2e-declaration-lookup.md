# tick.py grows with the e2e declaration lookup

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/tick.py:1051 (`_e2e_declaration`)

## Context
`_e2e_declaration` picks the declaring artifact, reads its fields and parses them inside `Tick`, next to dispatch, render and gates. It is a pure lookup over the pipeline and one artifact.

## Why it matters
Adds to a module already flagged as mixing concerns (`2026-11-09-tick-module-mixes-render-dispatch-and-gates`); each new stage feature lands in the same file.

## Next step
Move the lookup next to `E2eDeclaration` (`e2e.py`) as a function taking the pipeline and a field reader; revisit together with the tick split.
