# find_thread scans only the 50 newest threads

Severity: must
Effort: high
Status: resolved
Resolved in: T-0052 commit "fix(t3): match thread titles across the whole thread list"
Date: 2026-11-09
Source: plan 02-03 (T3Client.find_thread, RESEARCH Finding 2)
Related files:
- src/code_factory/clients/t3.py (FIND_THREAD_SCAN_LIMIT)

## Context
t3 0.1.7 has no CLI archive, so a project's thread list only grows.
`find_thread` looks at the 50 newest threads (title word first, then one
`thread show` per thread for the branch). A task whose thread is older than
that is missed.

Seen again 2026-11-10: 03-REVIEW WR-08: the list ordering of `t3 thread list` is still unverified (ASSUMPTION: if it is oldest-first the 50 scanned are the wrong ones), and verifier threads add one thread per verify run, so the 50 are reached sooner.

Seen again 2026-11-12 (T-0009): task threads are now archived when the task ends (done or cancelled), which keeps them out of the list. Verifier and acceptance session threads are now archived too, as soon as their run ends (T-0024; `2026-11-12-session-threads-not-archived` is resolved).

## Why it matters
A missed lookup lets a re-dispatch start a duplicate thread for a branch that
already has one.

## Next step
Revisit when a target project has more than 50 threads, or when a
`t3 thread lookup` log line shows `count` 50 with no match. Options: a t3
archive command in a later version, or Phase 3 storing `thread_id` on the task
before relying on lookup.

## Resolution
2026-11-16 (T-0052): the trigger fired (the code-factory project lists 83
threads). Title matching (task number, legacy branch-first title) now covers
every listed thread; only the fallback that runs one `thread show` per
untitled thread stays capped at the newest `FIND_THREAD_SCAN_LIMIT` (50). The
`t3 thread lookup` log line reports `count` (all listed) and `scanned` (the
fallback window). Ordering verified: t3 v0.1.9 help says "newest first", and a
live list is sorted by `updatedAt` descending.
