# T-0018 plan — Phase 3 review dead and inconsistent bits

Spec: `.code-factory/T-0018/spec.md` (approved). Base: 97d4755. One commit per step group
noted below (Conventional Commits). Run `make verify` at the end of each commit.

## Step 1 — drop `Task.verified_base_sha`, keep null legacy key loadable
Files: `src/code_factory/models.py`, `tests/test_models.py`.
- Delete line `verified_base_sha: str | None = None` (models.py:165).
- Add to `Task` a before-validator (above the existing `mode="after"` ones):
  ```python
  LEGACY_NULL_TASK_KEYS = ("verified_base_sha",)  # module-level, next to Task


  @model_validator(mode="before")
  @classmethod
  def drop_legacy_null_keys(cls, data: object) -> object:
      if not isinstance(data, dict):
          return data
      return {k: v for k, v in data.items() if not (k in LEGACY_NULL_TASK_KEYS and v is None)}
  ```
  Why-comment one line: "removed by L24 D-10; old task.yaml files carry it as null".
  Non-null value is left in place, so `extra="forbid"` rejects it. Type the param as
  `object` (no `Any`) so mypy strict passes; narrow with `isinstance(data, dict)`.
- Tests in `tests/test_models.py` (use existing `make_task` from `factories`):
  - `test_a_legacy_null_verified_base_sha_is_dropped_on_load`: dump a task to dict
    (`model_dump(mode="json")`), add `"verified_base_sha": None`, `Task.model_validate` ok,
    and `"verified_base_sha" not in result.model_dump()`.
  - `test_a_non_null_verified_base_sha_is_rejected`: same with `"abc123"` ->
    `pytest.raises(ValidationError, match="verified_base_sha")`.
- Check: `grep -rn --include=*.py verified_base_sha src tests` shows only models.py and the
  two new tests; acceptance checks 8, 9, 10, 11 pass.

## Step 2 — docs for the field
Files: `docs/design/v0.md` (delete line 160 `verified_base_sha: null  # ...` in the
task.yaml example), `docs/architecture/decision_log.md` L24 D-10 (line ~747): replace
"the field is unused (kept in `task.yaml`)" with "the field was removed (T-0018); a
legacy `verified_base_sha: null` is accepted and dropped on load, a non-null value is
rejected". Do not touch prior-art mentions (v0.md:42, :357).
- Check: acceptance check 12 (`grep -c "^verified_base_sha" docs/design/v0.md` -> 0).
Commit 1 (steps 1-2): `refactor(models): drop the unused verified_base_sha task field`.

## Step 3 — `CommandExecutor.prepare` refuses a task without a worktree
Files: `src/code_factory/stages/command.py`, `tests/test_stage_command.py`,
`tests/test_tick_dispatch.py`.
- `prepare(self, ctx)` (rename `_ctx` -> `ctx`):
  ```python
  if self.workdir(ctx) is None:
      raise StageSetupError(ctx.stage.name, "no worktree yet")
  return RunIntent()
  ```
  Keep the identical check in `start`. Extract the message to a module constant
  `ERROR_NO_WORKTREE = "no worktree yet"` and use it in both places.
  No new log line needed: `Tick._fail_setup` already logs `cannot start` with the reason.
- Test `tests/test_stage_command.py::test_prepare_without_a_worktree_is_a_setup_error`
  (mirror `test_start_without_a_worktree_is_a_setup_error`, line 327):
  `pytest.raises(StageSetupError, match="no worktree yet")` on
  `CommandExecutor(environ=BASE_ENVIRON).prepare(ctx_of(run_dir, None))`.
- Test `tests/test_tick_dispatch.py::test_command_stage_without_a_worktree_fails_setup_before_dispatch`:
  `rig = rig_for(tmp_path)`; `rig.seed("run_checks", artifacts={"spec": SPEC}, changes={"worktree": None})`;
  `rig.tick()`; `task = rig.task()`; assert `(task.status, task.stage) == (Status.QUEUED, "run_checks")`
  (default `max_attempts_per_stage` is 3), `task.attempt == 0`, `task.run is None`,
  `task.stage_attempts == {"run_checks": 1}`, `"no worktree yet" in task.last_error`,
  `rig.processes.spawned == []`, and no run dir left:
  `not any((rig.store.task_dir(TASK_ID) / "runs").glob("*run_checks*"))` — use whatever
  path helper the harness exposes (`rig.read`/`rig.store`); if the run-dir helper differs,
  assert via the store's `runs` directory of the task.
- Check: acceptance checks 13 and 14.
Commit 2: `fix(stages): refuse a command stage without a worktree before dispatch`.

## Step 4 — dry run honours STOP
Files: `src/code_factory/operations.py`, `src/code_factory/cli.py`,
`tests/test_show_and_tick.py`.
- `TickPlan`: add `is_stopped: bool = False` (last field, so existing constructors stay valid).
- `plan_tick`: first statement
  ```python
  if self.store.is_stopped():
      logger.info("tick stopped", extra={"reason": "STOP present"})
      return TickPlan(decisions=[], errors=[], is_stopped=True)
  ```
  (before `load_config` and before the lock, same order as `Tick.run`; writes nothing).
- `handle_tick` (cli.py:464): after getting `plan`, if `plan.is_stopped`:
  `print("tick stopped: STOP present"); return EXIT_OK` — reuse the same literal as
  `handle_tick_run`; extract it to a module constant `STOPPED_LINE` used by both.
- Test `test_tick_dry_run_reports_stop`: `store = mixed_store(tmp_path)`;
  `store.request_stop()`; `before = snapshot_store(store.tasks_dir)`; run
  `tick --dry-run`; assert `code == 0`, `out.strip() == "tick stopped: STOP present"`,
  `snapshot_store(...) == before`.
- Check: acceptance checks 1, 2, 3.

## Step 5 — dry run applies the daily-budget skip from `day_spend.json`
Files: `src/code_factory/operations.py`, `tests/test_show_and_tick.py`.
- New private method on `Operations` (decide and act separate; one operation):
  ```python
  def _is_day_over_budget(self, config: FactoryConfig) -> bool:
      try:
          spend = self.store.read_day_spend()
      except TaskUnreadableError as error:
          logger.warning("day spend unreadable", extra={"reason": str(error)})
          return False
      if spend is None or spend.day != day_start(self.now()).date():
          return False
      if not is_over_day_budget(spend.usd, config):
          return False
      logger.warning("daily budget reached", extra={"cost_usd": spend.usd})
      return True
  ```
  Import `day_start`, `is_over_day_budget` from `code_factory.health` (pure module; import
  contracts allow it). Check `TaskUnreadableError` is what `read_day_spend` raises for
  both invalid JSON and wrong shape: it calls `DaySpend.model_validate_json` and catches
  `ValidationError` -> `TaskUnreadableError`; `garbage` is a JSON parse error, which pydantic
  also reports as `ValidationError`, so it is covered. Verify with the acceptance check 7.
- In `plan_tick`, inside the lock after `load_tasks`, compute
  `is_day_over_budget = self._is_day_over_budget(config)` and pass
  `is_day_over_budget=is_day_over_budget` to `lifecycle.decide_dispatches`.
- Tests (each builds a store with one queued task via existing helpers `store_with` /
  `make_task`, and sets `budget_usd.per_day: 5` in factory.yaml — use `set_config_block`
  from `factories` if it fits, else append to `store.config_path`; write the record with
  `store.write_day_spend(DaySpend(day=..., usd=...))`; dates from `datetime.now(UTC)`,
  because the CLI clock is real):
  - `test_tick_dry_run_skips_on_daily_budget`: today, 6.0 -> line `T-0001  skip  -  daily_budget`.
  - `test_tick_dry_run_ignores_day_spend_of_another_day`: yesterday, 6.0 -> `T-0001  dispatch  discuss  slot_free`.
  - `test_tick_dry_run_with_unreadable_day_spend_still_prints_decisions`: write `garbage` to
    `store.tasks_dir / "day_spend.json"` -> exit 0, `slot_free` line present.
  Also keep `test_tick_dry_run_leaves_store_byte_identical` green (no write added).
- Check: acceptance checks 4, 5, 6, 7, 15.

## Step 6 — docs for the dry run
Files: `docs/architecture/decision_log.md` L24 bullet "Dry-run reads no usage" (line ~928):
replace with "**Dry-run reads no usage.** `tick --dry-run` plans with no usage read and
writes nothing, `last_tick_at` included. It honours STOP (prints `tick stopped: STOP
present`) and applies the day-budget skip from the last tick's `day_spend.json`
(amended by T-0018)." `docs/design/v0.md` lines 516-517: comment becomes
"--dry-run prints would-be dispatch / skip reasons, honours STOP and the last recorded
day spend, reads no usage, writes nothing".
Commit 3 (steps 4-6): `fix(tick): make the dry run report STOP and the daily budget skip`.

## Step 7 — resolve the debt item
Files: `docs/tech_debt/active/2026-11-10-phase-3-review-dead-bits.md` ->
`docs/tech_debt/resolved/` (`git mv`), `docs/tech_debt/INDEX.md`.
- In the file: `Status: resolved`, add `Resolved in: <sha of commit 3>` (use
  `git rev-parse --short HEAD` after commit 3; or list the three short shas).
- INDEX.md: delete the row at line 57 under `## Active`; add
  `- [must] [Phase 3 review dead and inconsistent bits](resolved/2026-11-10-phase-3-review-dead-bits.md)`
  under `## Resolved` (top of the list, matching neighbours' format).
- Check: acceptance check 16; `make verify` (the tech-debt label scan runs there).
Commit 4: `docs(tech-debt): resolve phase 3 review dead bits`.
  (CLAUDE.md says to move it in the same commit as the fix; since the fix spans three
  commits, alternative is to fold this into commit 3 with `Resolved in:` naming commits 1-2
  and "this commit". Prefer folding into commit 3 to follow the rule.)

## Step 8 — final gate
- `make verify; echo "exit=$?"` -> `exit=0` (acceptance check 17).
- Run all 17 acceptance checks from the spec as written; each must match its expected text.
- No tech-debt items to file unless something unexpected comes up.

## Rollback
Each commit reverts cleanly with `git revert`. Step 1 is the only on-disk-format change:
reverting it restores the field with default `None`, which also reads files written without
the key, so no task.yaml becomes unreadable in either direction.
