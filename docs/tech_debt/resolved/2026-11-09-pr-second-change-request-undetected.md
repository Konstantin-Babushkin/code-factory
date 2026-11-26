# A second change request without an approval in between is not detected

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-09
Source: plan 03-11 (PR state at the final gate, D-11)
Related files:
- src/code_factory/tick.py (`_check_publish_gate`)
- src/code_factory/lifecycle.py (`pr_event`)

## Context
Tick reacts to a change of PR state: `pr_event` returns nothing when the observed state equals `Task.pr_state`. After a changes-requested reject and a re-publish the task records `changes_requested` again, so a reviewer who requests changes a second time without approving in between leaves the state unchanged and the task waits at the gate. `CodeHost` reports one state per PR and no review timestamps. The operator can send the task back with `code-factory reject --notes`.

## Why it matters
A PR can sit at the final gate with unaddressed review comments and no alert; the only signal is the reviewer or the operator noticing the wait.

## Next step
Revisit when the first PR gets stuck this way. Fix: add a `CodeHost` method that returns the time of the latest review, store the last handled review time on the task, and let `pr_event` reject again when a newer change request exists.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
