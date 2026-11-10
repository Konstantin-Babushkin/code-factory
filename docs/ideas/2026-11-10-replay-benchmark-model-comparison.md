# Replay benchmark for model and prompt comparison

Date: 2026-11-10
Source: Warp "Software Factories as Infrastructure" talk (own benchmarks over public rankings), compared with the project
Related files:
- docs/architecture/decision_log.md (L08 verifier model, L24 D-13 usage)
- .planning/ROADMAP.md (Phase 5, replay fixture export criterion)

## Context
Phase 5 exports a finished task as a replay fixture (brief, base sha, verdict). Nothing replays it. The talk reruns saved real tasks on other models or prompts and compares correctness and cost.

## Why it matters
Picks the implementer and verifier model, and prompt changes, from measurements on this repo instead of public rankings. Needs a trustworthy correctness signal first: the only one today is `make verify` plus the cross-model verdict, and the talk's LLM-judge was itself unvalidated against human review.

## Next step
Revisit when at least 10 fixtures exist, the Codex verifier is live (tech debt `2026-11-06-codex-verifier-deferred`), and at least one non-code-factory target repo can run (needs the unspiked L09 question: do `discuss` and `plan` need a phase in the target's `.planning/ROADMAP.md`). Dogfood fixtures come from this repo only, so a default that wins here is a hypothesis until it wins elsewhere. The comparison is per installation: no user telemetry, users replay on their own fixtures.
