# Verifier worktrees left behind by a failed cleanup are never retried

Severity: nice
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-09
Source: plan 03-12 (verifier session, STAGE-03)
Related files:
- src/code_factory/stages/agent.py (`_release_session`)

## Context
A verify run ends in `_release_session`, which calls `clean_up` once and, on
`SourceControlError`, logs `verifier worktree left behind` and moves on (the verdict
must never wait on cleanup). Nothing retries it later: the lease is gone once the
verdict is applied, so the branch and path survive only in the log line. If a
crash lands between the release and the event commit, the next poll releases again
(cleanup tolerates already-gone steps), so only a persistent git failure leaks.

## Why it matters
Disk and stale `cf/...-NN-ai_review` branches pile up in the checkout. No data
loss and nothing reaches the task branch.

## Next step
Revisit when the Phase 4 reconciler exists: sweep branches matching
`<task branch>-NN-<verifier stage>` of finished tasks.
