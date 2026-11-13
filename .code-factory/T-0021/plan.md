# T-0021 plan: debt feeder failure brake

Human decision at the discuss gate (2026-11-13): **brake on `failed` only**. A `blocked`
debt task does NOT stop feeding (it is a question about that one task, not a systemic
failure). The saved discuss report still has the earlier "failed + blocked" text; the
tests below follow the human decision AND keep every saved acceptance check passable:
- check 1 (`-k debt_task_stops_feeding_with_a_warning` -> `2 passed`): one test,
  parametrized over two failed-debt scenarios (see step 2).
- check 3 (`-k waiting_or_held_debt_task_does_not_stop_feeding` -> `2 passed`): WAITING,
  HELD. `blocked` gets its own test with a name outside every check filter.

## Step 1. Brake in the feeder
File: src/code_factory/debt_feeder.py
- Import `Status` from `code_factory.status`.
- Add a pure helper:
  ```python
  def failed_debt_task(tasks: Sequence[Task]) -> Task | None:
      failed = [t for t in tasks if t.kind is TaskKind.DEBT and t.status is Status.FAILED]
      return min(failed, key=lambda t: t.id, default=None)
  ```
- In `DebtFeeder.feed`, directly after the `is_conveyor_work` early return and before
  `if loaded.errors:`:
  ```python
  braking = failed_debt_task(loaded.tasks)
  if braking is not None:
      _skip(f"debt task {braking.id} is failed")
      return None
  ```
  Log line = existing warning `debt feed skipped`, `reason` = `debt task T-0001 is failed`.
Check: step 2 tests.

## Step 2. Brake tests
File: tests/test_debt_feeder.py (reuse `rig_with`, `seed`, `feed`, `records`; `seed` with
`source=` makes a DEBT task).
- `test_a_failed_debt_task_stops_feeding_with_a_warning`, parametrized
  `ids=["one-failed", "lowest-id-named"]` over seeded tasks:
  - one-failed: `[("T-0001", FAILED, a.md)]`
  - lowest-id-named: `[("T-0002", FAILED, a.md), ("T-0001", FAILED, c.md)]` (seed T-0002 first)
  Backlog has `b.md`. Assert `feed(rig) is None`, `rig.source_control.fetched == []`,
  `records(caplog, "debt feed skipped")[0].__dict__["reason"] == "debt task T-0001 is failed"`.
- `test_a_cancelled_debt_task_releases_the_brake`: seed T-0001 CANCELLED source a.md;
  backlog a.md + b.md -> fed task `.source == b.md`.
- `test_a_waiting_or_held_debt_task_does_not_stop_feeding`, parametrize WAITING, HELD;
  debt task with source a.md; backlog b.md -> `feed(rig) is not None`.
- `test_a_blocked_debt_task_keeps_feeding`: same shape with BLOCKED -> fed.
- Existing `test_a_path_any_finished_task_carries_is_never_fed_again`: change parametrize
  to `[Status.DONE, Status.CANCELLED]` (FAILED + debt source now brakes; covered above).
- Leave `test_a_waiting_blocked_failed_or_held_task_does_not_stop_feeding` (feature tasks).
Check: `uv run pytest tests/test_debt_feeder.py -q` -> all passed.

## Step 3. Skip record in the store
File: src/code_factory/task_store.py
- `DEBT_SKIPPED_FILE = "debt_skipped.txt"` next to the other file constants.
- Methods on `TaskStore`:
  ```python
  def debt_skips(self) -> frozenset[str]:
      path = self.tasks_dir / DEBT_SKIPPED_FILE
      if not path.is_file():
          return frozenset()
      return frozenset(line for line in path.read_text(encoding="utf-8").splitlines() if line)


  def record_debt_skip(self, source: str) -> None:
      skips = self.debt_skips()
      if source in skips:
          return
      lines = sorted({*skips, source})
      write_text_atomic(self.tasks_dir / DEBT_SKIPPED_FILE, "".join(f"{l}\n" for l in lines))
  ```
File: tests/test_task_store.py
- `test_debt_skips_are_empty_without_a_file_and_recorded_once`: new store -> empty;
  record "a.md" twice -> `debt_skips() == {"a.md"}` and the file has exactly one line.
Check: `uv run pytest tests/test_task_store.py -q -k debt_skips` -> 1 passed;
`grep -c "debt_skipped.txt" src/code_factory/task_store.py` -> 1.

## Step 4. Oversized item warned once
File: src/code_factory/debt_feeder.py, `_read`:
- In the `len(text) > MAX_ITEM_CHARS` branch: if `path in self.store.debt_skips()` ->
  `logger.debug("debt item skipped", ...)` and return None; else `logger.warning(...)`
  as today, then `self.store.record_debt_skip(path)`, return None.
- `SourceControlError` branch unchanged.
File: tests/test_debt_feeder.py
- `test_an_oversized_item_is_warned_about_once_across_ticks`: backlog only a.md oversized
  (`item_text() + "x" * MAX_ITEM_CHARS`); `caplog.set_level(logging.WARNING)`;
  `feed(rig)` twice (each builds a fresh `DebtFeeder`) -> both None;
  `len([r for r in records(caplog, "debt item skipped") if r.levelno == logging.WARNING]) == 1`;
  `(rig.store.tasks_dir / "debt_skipped.txt").read_text() == f"{BACKLOG}/a.md\n"`.
- Existing `test_an_item_over_the_size_cap_is_skipped_with_a_warning` stays green
  (first sight still warns once).
Check: `uv run pytest tests/test_debt_feeder.py -q -k warned_about_once_across_ticks` -> 1 passed.

## Step 5. Docs
- docs/design/v0.md tasks-dir tree (near line 113, after `day_spend.json`): add
  `├── debt_skipped.txt             # backlog paths already warned as oversized, one per line; written by tick`.
- Close debt item in the same commit: edit
  docs/tech_debt/active/2026-11-11-debt-feeder-has-no-failure-brake.md -> `Status: resolved`
  plus `Resolved in: T-0021 "fix(debt-feeder): ..."` line (sha after commit is not
  knowable inside the same commit; follow the resolved/2026-11-06-run-failed-redispatch-gap.md
  style with the commit subject); `git mv` to docs/tech_debt/resolved/; move its INDEX row
  from `## Active` to the top of `## Resolved`, link path `resolved/...`.
Check: acceptance check 6 prints `1`, `1`, exit 0.

## Step 6. Gate and commit
- `make verify; echo "exit=$?"` -> `exit=0`.
- One commit: `fix(debt-feeder): stop feeding while a debt task is failed` (Conventional
  Commits, body notes blocked is excluded by human decision, and the once-only warning file).

## Acceptance check map
1 -> step 2 (2 params) | 2 -> step 2 | 3 -> step 2 | 4 -> step 4 | 5 -> step 3 |
6 -> step 5 | 7 -> step 6.

## Rollback
Revert the single commit; `debt_skipped.txt` left in a store is harmless (unread) and can
be deleted by hand.
