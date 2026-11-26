# tick.py mixes rendering, dispatch, reconcile, PR gates and spend in one class

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-09
Source: plan 03-11 (03-09 surfaced it at 538 lines)
Related files:
- src/code_factory/tick.py

## Context
`Tick` holds prompt and PR body rendering, dispatch, reconcile of executor results, the publish-gate poll, the spend snapshot and the run loop. Plan 03-09 flagged the file at 538 lines; plan 03-11 added the guards, the PR gate and the spend snapshot on top (the plan fixed the names in `tick.py`). Each block reads on its own, but the file now has several reasons to change.

## Why it matters
Every later tick change (03-13 end-to-end proof, Phase 4 watchdog hooks) lands in the same class and raises the chance of an accidental coupling between rendering and state transitions.

## Next step
Own scoped task before the next addition to `tick.py`: move `_render*` / `_consumed*` into a render-input module and the publish-gate and spend steps into their own modules that take the store and collaborators explicitly. No behavior change; the tick tests stay as they are.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
