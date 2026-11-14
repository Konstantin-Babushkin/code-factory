# Verifier and acceptance session threads are never archived

Severity: must
Effort: low
Status: resolved
Resolved in: commit "fix(tick): archive verifier and acceptance session threads" (T-0024)
Date: 2026-11-12
Source: T-0009 (task threads carry live status in T3, L29)
Related files:
- src/code_factory/stages/agent.py (the session `ThreadSpec`)
- src/code_factory/tick.py (`_flush_thread_updates`, main thread only)
- src/code_factory/models.py (`ThreadOutboxEntry`)

## Context
T-0009 archives the task's main thread when the task ends (done or cancelled). The
verifier and acceptance stages run in separate session threads, one per run, and
nothing renames, settles or archives them after they start (a non-goal of T-0009).
They still pile up in the project's thread list.

## Why it matters
`find_thread` scans only the 50 newest threads (`2026-11-09-find-thread-scan-limit`),
so every session thread brings the scan limit closer and can push a live task thread
out of reach, which lets a re-dispatch start a duplicate thread.

## Next step
When a task ends, queue an archive for each session thread id kept in the run
leases, through the same outbox. Revisit sooner if a `t3 thread lookup` log line
shows `count` 50 with no match.
