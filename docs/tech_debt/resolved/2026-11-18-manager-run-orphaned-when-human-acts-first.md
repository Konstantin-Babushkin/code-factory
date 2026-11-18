# Manager run is orphaned when the human resolves the task first

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: Task 7 fix round 1, commit "fix(manager): sweep orphaned runs, bound failed starts, isolate outcome recording"
Date: 2026-11-18
Source: Task 7 (manager runner) self-review
Related files:
- src/code_factory/manager_run.py (`_advance_task`, `_release`)
- src/code_factory/manager_store.py (`ManagerRun`, run records)

## Context
`ManagerRunner.advance` only polls a manager run while its task is still a candidate with
the same `decision_id`. When the human approves, rejects or answers while the manager
thread is still working, the candidate disappears (or gets a new journal length), so the
run record under `manager/runs/<decision_id>/` is never polled again: its session worktree
is never cleaned up, and in shadow mode no decision is recorded, so the agreement report
misses that gate.

## Why it matters
Each such race leaves a git worktree and branch `<task branch>-mgr-<n>` behind, and shadow
agreement under-counts the cases where the human was fastest.

## Next step
Add `ManagerStore.list_runs()` and, in `advance`, settle or release every run record whose
decision id has no current candidate and no decision record: record its verdict if one was
written (shadow), then `clean_up` the worktree with the branch guard.
