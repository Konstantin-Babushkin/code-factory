# WIP cap blocks rework bounced back to the capped stage

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: phase 1 code review (.planning/phases/01-lifecycle-rewrite/01-REVIEW.md), split out by T-0053
Related files:
- src/code_factory/lifecycle.py (`_slot_reason`)

## Context
**WR-03**: the WIP cap blocks every queued task at the capped stage, including rework
bounced back by `on_fail` / `on_reject`; L22 says stages already past it continue.
Claim is from reading `_slot_reason`, not reproduced.

## Why it matters
WR-03 stalls rework behind human reviews.

## Next step
Choose whether rework (tasks with a journal entry past the stage) bypasses the cap, and log the choice as a decision.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/ — same commit as the fix.
     Won't fix or merged (L32): set Status: wontfix, add `Closed: <date>, <reason>`,
     git mv into resolved/. -->
