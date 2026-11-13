# T-0024 spec: archive verifier and acceptance session threads

## Goal
Every verifier/acceptance session thread is archived in T3 as soon as its run lease
ends, through the existing thread outbox, so session threads stop filling the 50-thread
`find_thread` scan window.

## Grounding (read, not guessed)
- The brief says "when a task ends, archive each session thread id kept in the run
  leases". That is not possible as written: the task keeps only the *current* lease
  (`Task.run`), and every stage end, failure, gate and cancel sets `run=None`
  (`lifecycle.py`). Past session ids are gone by the time the task ends.
- So the trigger is moved to the moment the lease that owns the session is dropped.
  That covers every ending: stage done (any outcome, incl. questions), run failed,
  watchdog stall, budget stop, operator cancel. It also archives sooner, which is
  what the scan limit needs.
- The session thread is not used after its run: answers to questions go to the main
  thread (`lifecycle.py`, `task.thread_id`), and a retry gets a new session branch
  (`session_branch` includes the run dir), so `find_thread` never needs the old one.
- Archived threads leave `t3 thread list` (T-0009, `2026-11-09-find-thread-scan-limit`).

## Behaviour
1. Pure rule in `src/code_factory/thread_status.py`:
   `session_archive_entry(before: Task, after: Task) -> ThreadOutboxEntry | None`.
   Returns an entry when `before.run` is not None, `before.run.session` is not None,
   and (`after.run` is None or `after.run.id != before.run.id`). Otherwise None.
   Entry: `task_id=before.id`, `thread_id=before.run.session.thread_id`,
   `title=session_title(before.id, before.stage, before.title)` (same title the
   session was started with), `organize=Organize.ARCHIVE`.
   Table test in `tests/test_thread_status.py`, test name containing `session_archive`.
2. Both places that queue the main-thread update also queue this entry, after the
   task file is saved (same ordering as today):
   `Tick._queue_thread_update` (`tick.py`) and the operator path
   `_queue_thread_update` in `operations.py`. A failure to queue (OSError) logs a
   warning and never undoes the transition (same as the main entry).
   On queue success log INFO `"session thread archive queued"` with `task_id`,
   `thread_id`.
3. Outbox storage (`task_store.py`): a session entry must live in its own file next
   to the main one and never overwrite or be overwritten by `<task_id>.json`.
   The main entry keeps the file name `<task_id>.json` (existing outbox files stay
   readable). The session file name is derived from task id + thread id, safe for any
   thread id (ids look like `mcp:9d54...`), and never equals `<task_id>.json`.
   Re-queueing the same session entry is idempotent (same file). Save/drop act on
   the entry's own file, not on the task id alone.
4. Flush (`_flush_thread_updates`) sends session entries exactly like main archives:
   rename then archive; success drops the file and logs `"thread archived"`;
   `ThreadNotFound` on archive counts as done; other failures keep the entry with
   `attempts`+1 and `last_error`, abandoned after `THREAD_ARCHIVE_MAX_ATTEMPTS` (10).
   `_send_replaced_organize` keeps working only on the main entry.
5. Replay safety: a crash after queue and before flush leaves the file; the next tick
   sends it. Archiving an already-archived thread is harmless.
6. Close the debt item in the same commit: `Status: resolved` + fix sha,
   `git mv` to `docs/tech_debt/resolved/`, move the row in `docs/tech_debt/INDEX.md`
   to point at `resolved/`. Update the "Seen again" note in
   `2026-11-09-find-thread-scan-limit.md` to say session threads are now archived.

## Required tests (names exact; in `tests/test_tick_thread_status.py`)
- `test_a_finished_session_run_queues_an_archive_of_its_session_thread`
- `test_a_failed_session_run_queues_an_archive_of_its_session_thread`
- `test_an_operator_cancel_of_a_running_session_stage_archives_the_session_and_the_task_thread`
- `test_a_session_archive_does_not_replace_the_main_thread_update`
- `test_a_failed_session_archive_is_retried_and_abandoned_after_ten_attempts`
- `test_a_stage_without_a_session_queues_no_session_archive`
Each asserts on `FakeAgentIDE.organized` (and renamed titles / outbox files where it
matters), and that the task files are untouched by flush.

## Non-goals
- Archiving session threads that already piled up before this change (manual cleanup).
- Raising or removing the `find_thread` scan limit.
- Settling or marking session threads unread; changing session titles.
- Deleting session worktrees/branches (already done by `_release_session`).
- Keeping a history of past leases on the task.

## Acceptance checks

- Run `uv run pytest --collect-only -q tests/test_tick_thread_status.py | grep -oE '::(test_a_finished_session_run_queues_an_archive_of_its_session_thread|test_a_failed_session_run_queues_an_archive_of_its_session_thread|test_an_operator_cancel_of_a_running_session_stage_archives_the_session_and_the_task_thread|test_a_session_archive_does_not_replace_the_main_thread_update|test_a_failed_session_archive_is_retried_and_abandoned_after_ten_attempts|test_a_stage_without_a_session_queues_no_session_archive)(\[|$)' | sed -E 's/^::|\[$//g' | sort -u | wc -l` -> expected: 6
- Run `uv run pytest --collect-only -q tests/test_thread_status.py | grep -c '::test_[a-z_]*session_archive'` -> expected: a number of 1 or more
- Run `uv run pytest -q tests/test_tick_thread_status.py tests/test_thread_status.py -k session 2>&1 | tail -1` -> expected: one line that starts with `<N> passed` where N is 7 or more, and contains neither `failed` nor `error`
- Run `grep -rn '"session thread archive queued"' src/code_factory | wc -l` -> expected: a number of 1 or more
- Run `test -f docs/tech_debt/resolved/2026-11-12-session-threads-not-archived.md && test ! -e docs/tech_debt/active/2026-11-12-session-threads-not-archived.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-12-session-threads-not-archived.md` -> expected: 1
- Run `grep -c 'resolved/2026-11-12-session-threads-not-archived.md' docs/tech_debt/INDEX.md; grep -c 'active/2026-11-12-session-threads-not-archived.md' docs/tech_debt/INDEX.md` -> expected: two lines, `1` then `0`
- Run `make verify; echo exit=$?` -> expected: the last line is `exit=0`, and the pytest summary line above it says `passed` with no `failed`
