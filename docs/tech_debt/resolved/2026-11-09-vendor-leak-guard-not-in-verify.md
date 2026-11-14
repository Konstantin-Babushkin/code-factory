# SC3 vendor-leak check is one-time greps, not in make verify

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0034 commit "test(arch): guard vendor literals outside clients in make verify"
Date: 2026-11-09
Source: Phase 2 plan check (W4); accepted as debt by the operator 2026-11-09, no new guard now
Related files:
- tests/test_architecture.py
- src/code_factory/clients/
- .planning/phases/02-clients/02-04-PLAN.md (grep acceptance rows, Tasks 2-3)
- .planning/phases/02-clients/02-07-PLAN.md (grep acceptance row, Task 2)

## Context
ROADMAP Phase 2 SC3 says no vendor flag, JSON key or URL shape appears outside `clients/`. It was proven by greps run once in plan acceptance. import-linter stops imports, not copied literals.

## Why it matters
A later change can copy a vendor key (for example `threadId` or `reviewDecision`) into core and `make verify` stays green.

## Next step
Revisit at the first vendor-shape leak found in review, or at Phase 3 start (executors become the first core callers of the clients). Option: an AST test in `tests/test_architecture.py` scanning `src` outside `clients/` for a list of vendor literals.
