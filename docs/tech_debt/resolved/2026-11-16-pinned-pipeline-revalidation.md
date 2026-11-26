# Pinned pipeline load re-runs the full pipeline check

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: phase 1 code review (.planning/phases/01-lifecycle-rewrite/01-REVIEW.md), split out by T-0053
Related files:
- src/code_factory/pipeline.py (`parse_pinned`, `hasattr(BaseModel, name)`)

## Context
**WR-07**: pinned-pipeline load (`parse_pinned`) re-runs the full `check_pipeline`, whose
field-name rule uses `hasattr(BaseModel, name)`, so a pydantic upgrade can make in-flight
tasks unreadable. Claim is from reading the code, not reproduced.

## Why it matters
WR-07 can make in-flight tasks unreadable after a dependency upgrade.

## Next step
Choose a lighter check for pinned pipelines or a fixed reserved-name list.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/ — same commit as the fix.
     Won't fix or merged (L32): set Status: wontfix, add `Closed: <date>, <reason>`,
     git mv into resolved/. -->
