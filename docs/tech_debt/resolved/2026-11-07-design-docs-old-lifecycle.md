# Design v0 and workflow.md still describe the old fixed lifecycle

Severity: must
Status: resolved
Resolved in: this docs commit; code switch in 944aa7b
Date: 2026-11-07
Source: conversation, L18-L20 ingest (decision_log.md now targets the yaml stage pipeline)
Related files:
- docs/design/v0.md (§4 watchdog, §6 states and transitions, §8 stages table, §13 module layout, §14 delivery plan, §15 open questions)
- docs/architecture/workflow.md (§2 task state machine and the diagrams built on it)
- docs/architecture/decision_log.md (L18, L19, L20: the authority)

## Context
`v0.md` and `workflow.md` describe the fixed lifecycle: 13 named states
(`queued`, `aligning`, `awaiting_approval`, ... `done`), a hard-coded
align/implement/verify/rebase/publish stage list, and the M1-M5 delivery plan
(§14). L18-L20 replace it: a yaml stage pipeline, task state as `(stage, status)`,
a generic `StageDone(outcome)`, a gate on any stage, a code-first watchdog (L19)
and a reordered build order (L20: lifecycle rewrite first). Both docs conflict
with the log on states, stage names, gates, the watchdog (v0 §4 has a T3-scheduled
watchdog agent) and phase order. `v0.md` says nothing is locked unless it cites an
`Lxx`, so the log wins, but a reader of §6/§14 gets the wrong picture.

## Why it matters
Planning and agents read these docs on demand (AGENTS.md points at them). A plan
written from §14 or §6 re-creates the `Stage`/`TaskState` enums that L18 deletes.

## Next step
Revisit when the lifecycle-rewrite phase (ROADMAP Phase 1) lands: rewrite v0 §6,
§8, §13, §14, §15 and the workflow.md state machine to match L18-L20, or replace
them with pointers to the decision log. Same commit flips this item to resolved.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
