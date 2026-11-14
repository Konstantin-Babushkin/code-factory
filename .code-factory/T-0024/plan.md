# T-0024 plan: archive session threads when their run lease ends

Spec: `.code-factory/T-0024/spec.md`. One commit (fix + debt move), Conventional
Commits: `fix(tick): archive verifier and acceptance session threads`.

## Design pinned here (no choices left to the implementer)
- `ThreadOutboxEntry` (models.py) gets `is_session: bool = False`. Default keeps every
  existing outbox file readable and keeps main entries unchanged.
- Outbox file per entry: main = `<task_id>.json` (unchanged); session =
  `<task_id>.session-<sha256(thread_id).hexdigest()[:16]>.json`. Safe for ids like
  `mcp:9d54...`, never equal to the main name, same name on re-queue (idempotent).
- Trigger = the lease that owns a session is dropped or replaced (`before.run.session`
  set and `after.run` is None or has another id). One pure function covers done,
  failed, stall, budget stop and cancel.

## Steps

1. **Model field** — `src/code_factory/models.py`: add `is_session: bool = False` to
   `ThreadOutboxEntry`.
   Check: `uv run pytest -q tests/test_models.py tests/test_task_store.py` passes.

2. **Pure rule** — `src/code_factory/thread_status.py`: add and export
   `session_archive_entry(before: Task, after: Task) -> ThreadOutboxEntry | None`.
   None unless `before.run` and `before.run.session` are set and
   (`after.run is None` or `after.run.id != before.run.id`). Entry:
   `task_id=before.id`, `thread_id=before.run.session.thread_id`,
   `title=session_title(before.id, before.stage or "", before.title)`,
   `organize=Organize.ARCHIVE`, `is_session=True`.
   Test — `tests/test_thread_status.py`: parametrized table
   `test_session_archive_entry_follows_the_lease` with rows: session lease → no lease
   (entry); session lease → other lease id (entry); session lease → same lease id with
   progress (None); non-session lease → no lease (None); no lease before (None).
   Check: `uv run pytest -q tests/test_thread_status.py -k session_archive` passes.

3. **Store keys by entry** — `src/code_factory/task_store.py`:
   - `_thread_update_path(entry)` → main name or session name (above). Keep a
     task-id helper for `thread_update(task_id)` (main entry only, used by
     `_send_replaced_organize` and the archive upgrade).
   - `queue_thread_update`: apply the "keep ARCHIVE" upgrade only to main entries;
     session entries are saved as is.
   - `save_thread_update(entry)` writes to the entry's own path.
   - `drop_thread_update(entry: ThreadOutboxEntry)` (signature change from task id)
     unlinks the entry's own path; update callers in `tick.py`.
   - `thread_updates()` unchanged (globs `*.json`, both kinds).
   Test — `tests/test_task_store.py`: a main and a session entry for the same task
   both survive a save and are both listed; dropping one leaves the other.
   Check: `uv run pytest -q tests/test_task_store.py` passes.

4. **Queue on both paths** — after `save_transition`, next to the main-thread queue:
   - `src/code_factory/tick.py` `Tick._queue_thread_update`: also compute
     `session_archive_entry(task, new)`; if set, `self.store.queue_thread_update(...)`
     inside the same `OSError` guard style (own try, warning `"thread update not
     queued"` on failure, transition never undone), then INFO
     `"session thread archive queued"` with `task_id`, `thread_id`.
   - `src/code_factory/operations.py` `_queue_thread_update`: same.
   To avoid two copies, add one small helper per class `_queue_session_archive(old, new)`;
   do not add a shared module for it.
   Note: the session entry is queued even when the task has no main thread.

5. **Flush** — `src/code_factory/tick.py`: `_send_thread_update`,
   `_keep_or_abandon_archive` call `drop_thread_update(entry)`; nothing else changes:
   session entries go rename → archive, `ThreadNotFound` = done, 10 attempts max,
   logs `"thread archived"` / `"thread archive abandoned"`.
   `_send_replaced_organize` still reads only `thread_update(task_id)` (main).

6. **Tick tests** — `tests/test_tick_thread_status.py`, exact names, not parametrized.
   Drive an `ai_review` session the way `codex_verifier_run` in
   `tests/test_tick_budget.py` does (seed `ai_review` with review artifacts + plan,
   tick once, read `run.session.thread_id`); assert on `rig.ide.renamed`,
   `rig.ide.organized`, `rig.store.thread_updates()`:
   - `test_a_finished_session_run_queues_an_archive_of_its_session_thread` — report
     written, thread settled, tick → session id renamed to its session title and
     `(session_id, ARCHIVE)` in `organized`; outbox empty after.
   - `test_a_failed_session_run_queues_an_archive_of_its_session_thread` — session
     thread FAILED → RunFailed → session archived.
   - `test_an_operator_cancel_of_a_running_session_stage_archives_the_session_and_the_task_thread`
     — `Operations.cancel` while running: two outbox entries; next tick archives both
     THREAD and the session id.
   - `test_a_session_archive_does_not_replace_the_main_thread_update` — queue a main
     SETTLE entry and a session entry for the same task; both listed; tick sends both.
   - `test_a_failed_session_archive_is_retried_and_abandoned_after_ten_attempts` —
     `archive_error` set, session entry queued, 9 ticks keep it with `attempts` rising,
     10th drops it and logs `"thread archive abandoned"`.
   - `test_a_stage_without_a_session_queues_no_session_archive` — a normal agent stage
     (`discuss`) finishing queues only the main entry (no `is_session` entry).
   Also add an INFO log assertion for `"session thread archive queued"` in the first test.
   Check: spec acceptance checks 1–4.

7. **Docs / debt close** (same commit):
   - In `docs/tech_debt/active/2026-11-12-session-threads-not-archived.md` set
     `Status: resolved` and add under it, matching the existing resolved files:
     `Resolved in: commit "fix(tick): archive verifier and acceptance session threads" (T-0024)`.
     Then `git mv` it to `docs/tech_debt/resolved/`.
   - `docs/tech_debt/INDEX.md`: move the row to the resolved section with the
     `resolved/` path.
   - `docs/tech_debt/active/2026-11-09-find-thread-scan-limit.md`: in the "Seen again"
     note, say session threads are now archived when their run ends (T-0024).
   Check: spec acceptance checks 5–6.

8. **Gate** — `make verify`. Check: spec acceptance check 7 (`exit=0`, pytest
   summary `passed`, no `failed`).

## Rollback
Revert the one commit. Session outbox files left behind (`<task>.session-*.json`)
no longer parse after a revert (unknown field `is_session`); the store logs
`thread outbox entry unreadable` and skips them, so the tick keeps working. Delete
`thread_outbox/*.session-*.json` by hand to silence the warning.
