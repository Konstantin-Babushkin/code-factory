# Drop cost tracking and budgets if T3 reports usage

Date: 2026-11-10
Source: Phase 4 discuss, operator asked "maybe we drop cost tracking? T3 does it anyway?"
Related files:
- src/code_factory/usage.py
- src/code_factory/clients/claude_usage.py
- src/code_factory/health.py (run_cost_usd, budget predicates)
- docs/architecture/decision_log.md (L24 D-13, L25)

## Context
Cost is computed as tokens (Claude transcripts, the only reader built) times `prices` in `factory.yaml`. It feeds `budget_usd.per_task` / `per_day`, the PR body cost line, and an unpriced model refuses the tick. The operator suspects T3 already shows usage. Unverified: `ThreadState` (`t3 thread show --json`) carries no usage, and no T3 usage source was found in Phase 3.

## Why it matters
Removes the price table, the usage readers and the tick refusal path. But budgets are the only cap on paid-API drain; a T3 display cannot stop dispatch. Dropping cost also removes the PR cost line and the watchdog `budget_breach` check.

## Next step
Revisit when a T3 usage source is verified and the operator accepts losing the budget caps; then amend L24/L25 as its own change.
