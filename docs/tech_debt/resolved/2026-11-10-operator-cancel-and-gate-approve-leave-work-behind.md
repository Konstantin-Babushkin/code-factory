# Operator cancel and PR-gate approve leave processes and worktrees

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md IN-04, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/operations.py:287-288 (`cancel`)
- src/code_factory/lifecycle.py:367-369, 413-416
- src/code_factory/tick.py (`_clean_up`)

## Context
`cancel` on a RUNNING task only clears the lease: a detached command keeps running and a verifier worktree stays. Operator `approve` at the PR gate marks the task done without the worktree and branch cleanup the merge path performs. A failing `_clean_up` is retried every tick with a log line, no bound and no alarm (plan 03-19 adds a refusal that makes a stuck cleanup more visible, not bounded).
Spike evidence (2026-11-18, throwaway repo): after `cancel` plus a tick, the task worktree and the T3 thread, still waiting on its question, remained: `skip terminal`.

## Why it matters
Runaway processes and stale worktrees pile up on the factory volume, and a stuck cleanup repeats forever without an attempt count.

## Next step
Have `cancel` call the executor's `cancel` hook before clearing the lease, run the same cleanup on operator approve, and persist an attempt count and last error for `_clean_up` with an alert when it is exhausted.
