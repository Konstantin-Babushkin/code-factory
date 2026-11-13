# T-0021 spec: debt feeder failure brake

## Goal
Stop the debt feeder from creating new debt tasks while any debt-kind task is `failed`, so a systemic failure (bad prompt, broken verify) costs one task, not the
backlog and the daily budget. Warn about an oversized backlog item once, not on every tick.

## Behavior (src/code_factory/debt_feeder.py)
1. Brake. In `DebtFeeder.feed`, right after the existing `is_conveyor_work` early return
   and before the `loaded.errors` check and any `fetch_base` call: if any task in
   `loaded.tasks` has `kind is TaskKind.DEBT` and `status is Status.FAILED`,
   call `_skip(f"debt task {task.id} is {task.status.value}")` (first such task by id)
   and return `None`. Log line: warning `debt feed skipped`, extra `reason`
   e.g. `debt task T-0001 is failed`.
   - Feature tasks never brake. Debt tasks in `waiting` / `held` / `blocked` do not brake.
     `blocked` is excluded on purpose (human decision 2026-11-13): it means the agent asked a
     human about that one task, not a systemic failure, so it must not idle the feeder.
   - Release: operator `cancel` (task becomes `cancelled`, finished, no brake) or
     `retry` (task becomes `queued` -> conveyor work, feeder idle until it ends).
   - "N consecutive failures" from the backlog item is dropped: a failed debt task stays
     `failed` until a human acts, so "any failed" already stops at the first failure.
2. Oversized item warned once. Each tick is its own process (daemon `run_job` spawns
   `code-factory tick`), so "once" needs state on disk. Add to `TaskStore`:
   - `debt_skips() -> frozenset[str]`: paths read from `<tasks_dir>/debt_skipped.txt`
     (one path per line; missing file -> empty set).
   - `record_debt_skip(path: str) -> None`: append the path, written atomically
     (`write_text_atomic` of old lines + new line), no duplicates.
   In `DebtFeeder._read`, an item over `MAX_ITEM_CHARS` is still skipped every time; the
   warning `debt item skipped` (reason `over 20000 characters`) is logged and the path
   recorded only when the path is not already in `debt_skips()`; otherwise log at DEBUG.
   The `SourceControlError` skip path is unchanged (transient errors keep warning).
   The runner is the writer of this file (feeder runs inside `tick`), so invariant holds.

## Tests (tests/test_debt_feeder.py), exact names used by the checks
- `test_a_failed_debt_task_stops_feeding_with_a_warning`: seed a debt task (with `source`)
  in `Status.FAILED` plus a fresh backlog item -> `feed` returns `None`,
  `rig.source_control.fetched == []`, the `debt feed skipped` record has reason
  `debt task T-0001 is failed`.
- `test_a_cancelled_debt_task_releases_the_brake`: debt task `cancelled` with source a.md,
  backlog has b.md -> fed task source is b.md.
- `test_a_waiting_held_or_blocked_debt_task_does_not_stop_feeding` parametrized `WAITING`,
  `HELD`, `BLOCKED` (debt task with `source`) -> a task is fed.
- `test_an_oversized_item_is_warned_about_once_across_ticks`: backlog has an oversized
  a.md and nothing else; call `feed` twice with two fresh `DebtFeeder` instances
  (`feed(rig)` helper already builds a new one) -> both return `None`, exactly one
  `debt item skipped` record total, and `debt_skipped.txt` in `rig.store.tasks_dir` lists a.md.
- Existing `test_a_path_any_finished_task_carries_is_never_fed_again` currently
  parametrizes `Status.FAILED` with a debt source; that case now brakes. Drop `FAILED`
  from its parametrize (keep DONE, CANCELLED). Keep
  `test_a_waiting_blocked_failed_or_held_task_does_not_stop_feeding` (feature tasks) as is.
- A `TaskStore` round-trip test for `debt_skips` / `record_debt_skip` in
  tests/test_task_store.py (missing file -> empty; record twice -> one line).

## Finishing
Close the backlog item in the same commit: set `Status: resolved` + `Resolved in:` line,
`git mv` docs/tech_debt/active/2026-11-11-debt-feeder-has-no-failure-brake.md to
docs/tech_debt/resolved/, move its row in docs/tech_debt/INDEX.md.

## Non-goals
- No consecutive-failure counter, no config knob for the brake.
- No alert on brake (log only); no change to unreadable-item warnings or the
  `debt feed skipped` warning repeating each idle tick while braked (one log line, no API spend).
- No auto-retry or auto-cancel of failed debt tasks.
- No change to ranking, brief text, or dispatch.

## Acceptance checks
1. `uv run pytest tests/test_debt_feeder.py -q -k "debt_task_stops_feeding_with_a_warning" 2>&1 | tail -1` -> expected: line starts `1 passed,` and contains `deselected`, no `failed`.
2. `uv run pytest tests/test_debt_feeder.py -q -k "cancelled_debt_task_releases_the_brake" 2>&1 | tail -1` -> expected: starts `1 passed,`.
3. `uv run pytest tests/test_debt_feeder.py -q -k "waiting_held_or_blocked_debt_task_does_not_stop_feeding" 2>&1 | tail -1` -> expected: starts `3 passed,`.
4. `uv run pytest tests/test_debt_feeder.py -q -k "warned_about_once_across_ticks" 2>&1 | tail -1` -> expected: starts `1 passed,`.
5. `grep -c "debt_skipped.txt" src/code_factory/task_store.py` -> expected: `1` or more.
6. `test ! -e docs/tech_debt/active/2026-11-11-debt-feeder-has-no-failure-brake.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-11-debt-feeder-has-no-failure-brake.md && grep -c 'resolved/2026-11-11-debt-feeder-has-no-failure-brake.md' docs/tech_debt/INDEX.md` -> expected: prints `1` then `1`, exit 0.
7. `make verify; echo "exit=$?"` -> expected: last line `exit=0`.

## Open questions (non-blocking, default chosen)
- "Log once" persisted in `<tasks_dir>/debt_skipped.txt` (chosen). Alternatives: once per
  process only (useless: each tick is a new process), or drop the "once" part. If the item
  later shrinks under the cap it is fed normally; if it grows again it is not re-warned.
