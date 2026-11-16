---
phase: quick-261114-1vi
plan: 01
subsystem: docs
tags: [docs, mermaid, L26]
status: complete
requirements: [T-0035]
key-files:
  modified:
    - docs/architecture/workflow.md
    - docs/tech_debt/resolved/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md
  created:
    - docs/tech_debt/active/2026-11-14-workflow-failure-diagram-sends-operator-commands-to-tick.md
commits: 1
plan_head_before: 8011a7d
plan_head_after: 875ece0
actuals:
  tasks: 3
  commits: 1
---

# Phase quick-261114-1vi Plan 01: workflow.md diagrams, watchdog sends alerts, daemon schedules Summary

workflow.md sections 1, 3, 4, 5 now show `code-factory daemon` scheduling tick and watchdog, and the watchdog as the only Telegram sender (L26 D-01, D-13); the deferred red-base and usage-limit blocks are gone from section 5.

Commit: 875ece0 `docs(architecture): workflow diagrams send alerts from the watchdog, scheduled by the daemon`.

## Spec checks (run from repo root, before commit)

1. `grep -niE '^\s*tick\b[^:]*->>?\s*tg\b' docs/architecture/workflow.md; echo rc=$?` -> `rc=1`
2. `grep -ci 'external scheduler' docs/architecture/workflow.md` -> `0`
3. section 1 grep -c for daemon->tick, daemon->wd, wd->tg -> `1`, `1`, `1`
4. section 4 grep ->
   ```
       participant Dmn as code-factory daemon
       participant WD as watchdog
       Dmn->>Tick: code-factory tick (every tick.every_minutes)
       Dmn->>WD: code-factory watchdog (every check_every_minutes, L19 checks, then runbook)
       WD->>TG: alerts from store state, deduped by alerts.jsonl (L26 D-03)
   ```
5. `WD->>TG:` counts in sections 3 and 5 -> `2`, `2`
6. `grep -cE 'paused until|base is red'` -> `0`
7. `grep -c '^```mermaid'` -> `6`
8. `test ! -e active/... && grep -c '^Status: resolved' resolved/... && grep -c 'resolved/...' docs/tech_debt/INDEX.md` -> `1`, then `0` with rc=1. Expected failure: per operator decision (INDEX removed on main, L35) docs/tech_debt/INDEX.md was not touched.
9. `git diff --name-only main...HEAD` (after commit) -> `docs/architecture/workflow.md`, the new active debt file, the resolved debt file (rename shows as the resolved path). All allowed.
10. `make verify` -> exit 0, `2438 passed, 6 deselected in 335.24s (0:05:35)`. The pre-commit hook also passed on commit.

Extra: Task 1 guards passed (no `;` in sequence message lines; sections 2 and 6 byte-identical to HEAD); `tests/test_tech_debt_labels.py` 8 passed.

## Deviations from Plan

- Section 4 `Dmn->>WD:` message uses a comma instead of the semicolon from plan.md Step 3 (Mermaid sequence lexer treats `;` as a statement separator). Already declared in the plan.
- Check 8's INDEX.md part fails by operator decision (see above), not a defect.

## Debt filed

`docs/tech_debt/active/2026-11-14-workflow-failure-diagram-sends-operator-commands-to-tick.md` (Severity: nice, Effort: low): section 5 draws `retry`/`answer` as `Op->>Tick:` instead of `Op->>CLI:`.

## Rollback

`git revert 875ece0` (docs only).

## Known Stubs

None.

## Self-Check: PASSED

- workflow.md, resolved debt file, new active debt file exist; old active file absent.
- Commit 875ece0 is an ancestor of HEAD.
