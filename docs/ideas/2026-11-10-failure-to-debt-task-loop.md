# Recurring factory failure becomes a debt task automatically

Date: 2026-11-10
Source: Warp "Software Factories as Infrastructure" talk (self-improvement loop), compared with the project
Related files:
- docs/architecture/decision_log.md (L19 watchdog, L20 scope)
- .planning/ROADMAP.md (Phase 5, stats criterion)

## Context
Phase 5 `stats` flags a stage that fails at least N times across tasks; the operator files the tech-debt item by hand. The talk closes the loop: a recurring failure produces a proposed change to prompts or the pipeline yaml, reviewed as a PR.

Fowler "Harness engineering" (2026-11-27 addition) names the same loop the steering loop: fix the
guide (AGENTS.md, prompt, skill) or the sensor (lint rule, test) that let the failure through, not
only the code.

## Why it matters
Turns the conveyor's own failure history into work for itself. Risk: the feeder reads `docs/tech_debt/active`, so an automatic writer there is a second writer into the target repo and needs its own decision on dedupe and who files the item.

## Next step
Revisit when `stats` has run over a real dogfood journal and the manual flag proved useful at least a few times.
