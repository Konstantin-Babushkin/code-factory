# Phase 3 review dead and inconsistent bits

Severity: must
Effort: low
Status: resolved
Resolved in: aa035e5, 38e1b48 and T-0018 commit "fix(tick): make the dry run report STOP and the daily budget skip"
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md IN-05, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/models.py:155 (`Task.verified_base_sha`)
- src/code_factory/stages/command.py:82-88 (`CommandExecutor.prepare`)
- src/code_factory/operations.py:422-427 (`plan_tick`)

## Context
`Task.verified_base_sha` is never read or written (L24 D-10 keeps it in `task.yaml`). `CommandExecutor.prepare` does not check for a worktree, unlike the other executors, so the failure shows after `Dispatch` and costs an attempt instead of being refused up front. `plan_tick` (the `--dry-run` path) ignores STOP and the budgets that the real tick applies, so the dry-run report can disagree with a real tick.

## Why it matters
A persisted dead field is costly to remove later, the command stage wastes an attempt on a missing worktree, and the dry run misleads the operator.

## Next step
Drop the field with the next `task.yaml` change, add the worktree check to `CommandExecutor.prepare`, and make `plan_tick` report STOP and the budget skips.
