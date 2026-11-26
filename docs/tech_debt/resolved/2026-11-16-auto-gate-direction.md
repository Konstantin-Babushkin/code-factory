# Auto gate assumes lower is better for any gate field

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: phase 1 code review (.planning/phases/01-lifecycle-rewrite/01-REVIEW.md), split out by T-0053
Related files:
- src/code_factory/lifecycle.py (auto gate `gate_value <= max_ambiguity`)

## Context
**WR-11**: the auto gate applies `gate_value <= max_ambiguity` to any `gate_field`, so a
higher-is-better field is silently inverted. Claim is from reading the code, not reproduced.

## Why it matters
WR-11 inverts a custom gate.

## Next step
Choose between a direction setting per gate field and restricting `gate_field` to lower-is-better fields.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/ — same commit as the fix.
     Won't fix or merged (L32): set Status: wontfix, add `Closed: <date>, <reason>`,
     git mv into resolved/. -->
