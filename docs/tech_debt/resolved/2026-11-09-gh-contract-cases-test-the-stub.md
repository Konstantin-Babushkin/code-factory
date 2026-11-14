# gh-stub contract cases for open vs closed PR only test the stub

Severity: nice
Effort: high
Status: wontfix
Closed: 2026-11-12, merged into 2026-11-06-gh-telegram-live-smoke-deferred (the fix is the same live probe)
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-06), filed by plan 02-08
Related files:
- tests/test_ports_contract.py:256 (`is_head_open` in the gh-stub builder)

## Context
The stub's `pr create` route is chosen by the same `is_head_open` predicate the test asserts, so the closed-PR-does-not-block case is not proven for real gh. The client only classifies on the fixture text.

## Why it matters
The passing case reads as proof of behavior that only gh itself decides.

## Next step
Revisit when the live gh probe of `2026-11-06-gh-telegram-live-smoke-deferred` runs. Fix: treat these cases as parse and classification checks and prove the closed-PR behavior in the live probe.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
