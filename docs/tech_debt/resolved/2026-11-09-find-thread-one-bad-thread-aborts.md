# One unreadable thread aborts find_thread

Severity: must
Effort: low
Status: resolved
Resolved in: this commit (fix(t3): skip unreadable threads in find_thread)
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md WR-06), filed by plan 02-08
Related files:
- src/code_factory/clients/t3.py:246 (`_thread_on_branch`)
- src/code_factory/clients/t3.py:147 (`find_thread`)

## Context
In `_thread_on_branch` only `ThreadNotFound` is skipped. An unknown status or odd `thread show` output from any unrelated thread raises `AgentIDEError`, which fails `find_thread` and so every `start_thread`. Related: `2026-11-09-find-thread-scan-limit`.

Seen again 2026-11-10: 03-REVIEW WR-08: after plan 03-16 a bare `AgentIDEError` from an unrelated thread is counted as a permanent run error instead of wedging the tick, but it still costs the task an attempt; the fallback still runs one `show` subprocess per candidate.

## Why it matters
One stale or foreign thread blocks all new work for the project, and no retry fixes it. There is no bound and no signal beyond the failure.

## Next step
Revisit when Phase 3 dispatch starts calling `start_thread`, or at the first `find_thread` failure naming `thread show` in logs. Fix: log a warning with the thread id and continue for non-matching threads; raise a typed lookup-uncertain error only when nothing matched and a scan error occurred.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
