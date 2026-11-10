# LLM judge on top of mechanical run scores

Date: 2026-11-10
Source: Warp "Software Factories as Infrastructure" talk (LLM-as-a-Judge scoring), compared with the project
Related files:
- docs/architecture/decision_log.md (L07 deterministic tick, I04 watchdog LLM enrichment)
- .planning/ROADMAP.md (Phase 5, per-run score record criterion)

## Context
Phase 5 writes a per-run score from mechanical facts only. The talk scores behavior with an LLM judge (for example redundant tests) to detect recurring failure modes.

## Why it matters
Catches quality problems that counters cannot see. Conflicts with the core value that state transitions are decided by deterministic code, so a judge may only add an advisory field to the score record, never gate or route. Its accuracy needs checking against human review before anyone trusts it.

## Next step
Revisit when the mechanical scores exist and a quality problem shows up that they miss; then log the judge as advisory-only in a new `Lxx`.
