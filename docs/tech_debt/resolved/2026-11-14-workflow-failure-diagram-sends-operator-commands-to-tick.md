# workflow.md failure diagram sends operator commands to tick

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-14
Source: T-0035 (spec non-goal)

Related files:
- docs/architecture/workflow.md (section 5, the two `Op->>Tick:` lines)

## Context
Section 5 draws `code-factory retry` and `code-factory answer` as `Op->>Tick:`,
but they are operator CLI commands. Section 3 already draws operator commands as
`Op->>CLI:`.

## Why it matters
Readers get the wrong handler for operator commands, and section 5 is
inconsistent with section 3.

## Next step
Add a `CLI` participant to section 5 and redraw the two lines as `Op->>CLI:`.
