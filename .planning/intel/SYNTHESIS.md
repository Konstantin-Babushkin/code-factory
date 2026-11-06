# Synthesis Summary

Mode: new. Precedence: ADR > SPEC > PRD > DOC (manifest overrides: decision_log 0, v0 1, workflow 2, DOCs 3).

## Docs by type (5)
- ADR: 1 (docs/architecture/decision_log.md, bundles L01-L14)
- SPEC: 2 (docs/design/v0.md, docs/architecture/workflow.md)
- PRD: 0
- DOC: 2 (docs/architecture/overview.md, docs/CODING_VALUES.md)
- UNKNOWN: 0

## Decisions locked: 14
L01-L14, all from docs/architecture/decision_log.md. See decisions.md.

## Requirements: 0
No PRDs in the ingest set. See requirements.md. Requirement-like content: constraints.md and the delivery plan in context.md.

## Constraints: 14
- schema: 3 (task dir layout, task.yaml, factory.yaml)
- protocol: 6 (lifecycle states, transitions, tick algorithm, operator intervention, T3 liveness/completion signals, derived state machine)
- api-contract: 3 (stages/agent contract, operator CLI, module layout + import contracts)
- nfr: 2 (failure handling and alerts, security)
SPEC is DRAFT: only items citing an Lxx are locked.

## Context topics: 9
Architecture overview, sources of truth, goal/roles/non-goals, prior art, spike findings, delivery plan (M0-M5; M0 DONE), open questions (O9 deferred, O10 open), coding values, workflow diagrams pointer.

## Conflicts
0 blockers, 2 warnings (pydantic/pyyaml dependency approval; v0<->workflow reference cycle treated as benign), 8 info (auto-resolved workflow vs v0; others). Detail: /home/kb/Documents/workspace/mad_devs/code-factory/.planning/INGEST-CONFLICTS.md

## Files
- /home/kb/Documents/workspace/mad_devs/code-factory/.planning/intel/decisions.md
- /home/kb/Documents/workspace/mad_devs/code-factory/.planning/intel/requirements.md
- /home/kb/Documents/workspace/mad_devs/code-factory/.planning/intel/constraints.md
- /home/kb/Documents/workspace/mad_devs/code-factory/.planning/intel/context.md
