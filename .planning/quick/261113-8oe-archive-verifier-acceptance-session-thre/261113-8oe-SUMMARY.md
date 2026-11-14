---
phase: quick-261113-8oe
plan: 01
subsystem: tick / thread outbox
tags: [t3, thread-outbox, session-threads, T-0024]
requires: []
provides:
  - "session_archive_entry rule: verifier/acceptance session thread archived when its run lease ends"
  - "per-entry outbox files (main and session side by side)"
affects: [src/code_factory/tick.py, src/code_factory/operations.py, src/code_factory/task_store.py]
key-files:
  modified:
    - src/code_factory/models.py
    - src/code_factory/thread_status.py
    - src/code_factory/task_store.py
    - src/code_factory/tick.py
    - src/code_factory/operations.py
    - tests/test_thread_status.py
    - tests/test_task_store.py
    - tests/test_tick_thread_status.py
    - tests/test_observability.py
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/active/2026-11-09-find-thread-scan-limit.md
  moved:
    - docs/tech_debt/resolved/2026-11-12-session-threads-not-archived.md
decisions:
  - "Session outbox file name is T-xxxx.session-<sha256(thread_id)[:16]>.json; main keeps T-xxxx.json"
metrics:
  tasks: 3
  files: 12
status: complete
actuals:
  tasks: 3
  commits: 1
plan_head_before: 8011a7d
plan_head_after: 06cf491a360bf03d9ec0d7713ff1c8b9774a6273
---

# Phase quick-261113-8oe Plan 01: Archive verifier and acceptance session threads Summary

Session threads are renamed to their start title and archived in T3 through the existing thread outbox as soon as the run lease that owns them ends (stage done, run failed, operator cancel), with a per-entry outbox file so session and main entries never overwrite each other.

Commit: `06cf491` `fix(tick): archive verifier and acceptance session threads` (single commit, includes the debt move).

## Acceptance checks

1. Six required tick tests collected: `6`
2. `session_archive` table test collected in tests/test_thread_status.py: `5`
3. `-k session` run: `12 passed, 40 deselected in 8.93s`
4. `"session thread archive queued"` occurrences in src: `2` (tick.py, operations.py)
5. Debt file in resolved/, gone from active/, `^Status: resolved` count: `1`
6. INDEX.md links: resolved `1`, active `0`
7. `make verify; echo exit=$?`: `2452 passed, 6 deselected in 378.78s (0:06:18)` then `exit=0`

## RED evidence (TDD)

- Task 1: target `test_a_session_entry_and_the_main_entry_of_a_task_are_kept_side_by_side` failed on its two-entries assertion (session entry overwrote `T-0001.json`); rule rows "lease dropped" and "lease replaced by another id" failed on `== expected` (got None from the stub). `RED_EVIDENCE_OK` (record: red/task1.json).
- Task 2: target `test_a_finished_session_run_queues_an_archive_of_its_session_thread` failed on the missing `(thread-2, session title)` rename; finished, failed, cancel and queue-failure tests failed likewise. `RED_EVIDENCE_OK` (record: red/task2.json).

## Deviations from Plan

**1. [Rule 1 - Bug] Observability test broke on the new log lines**
- **Found during:** Task 3 first `make verify` (2 failures in tests/test_observability.py)
- **Issue:** (a) the `session thread archive queued` line lacked `stage`/`attempt`/`run_id`, which every task line inside a run must carry; (b) session archives are flushed at the end of a tick, often while the next stage's lease is already open, so the existing `thread archived` flush line (no run_id by design, `thread_log_extra`) tripped the "every line inside a run carries the lease key" check.
- **Fix:** the queue line in `Tick._queue_session_archive` now carries `stage`, `attempt`, `run_id` of the ending lease; tests/test_observability.py skips outbox-flush events (`thread archived`, `thread already gone`, `thread archive abandoned`, `thread status update failed`) in the lease-key check, since they describe the thread outbox, not the run. This adds a 12th file to the commit (plan expected 11).
- **Commit:** 06cf491

Otherwise the plan was executed as written. No auth gates.

## Known Stubs

None.

## Rollback

Revert the one commit. Leftover `thread_outbox/*.session-*.json` files then fail to parse, are logged as `thread outbox entry unreadable` and skipped, and can be deleted by hand.

## Debt

No new debt or idea item filed. One item resolved: docs/tech_debt/resolved/2026-11-12-session-threads-not-archived.md.

## Self-Check: PASSED

Commit 06cf491 is HEAD, all 12 paths are in it, nothing under .code-factory/ or .planning/ was committed, git status clean for src, tests, docs.
