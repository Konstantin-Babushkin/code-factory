# T-0018 spec — Phase 3 review dead and inconsistent bits

Source: `docs/tech_debt/active/2026-11-10-phase-3-review-dead-bits.md` (Severity must, Effort low).
Three small fixes, one task. All file/line references were read on this branch (base 97d4755).

## Goal

1. **Drop `Task.verified_base_sha`.** It is declared at `src/code_factory/models.py:165`,
   never read or written by any code (L24 D-10 made it dead). Remove the field.
   *Compatibility (required):* `Task` uses `extra="forbid"` (`FrozenModel`, models.py:13), and
   every existing `task.yaml` on disk carries `verified_base_sha: null` (18 files in the live
   dogfood store, including this task's own file). Removing the field alone would make all of
   them unreadable. So `Task` must accept the legacy key **only when its value is null** and
   discard it (e.g. a `model_validator(mode="before")` that pops `verified_base_sha` when it is
   `None`). A non-null value still fails validation as an extra key (it was never written, so
   rejecting it keeps validation strict). The next `save_task` writes the file without the key.
   No migration command, no bulk rewrite.
2. **`CommandExecutor.prepare` refuses a task without a worktree.** Today
   (`src/code_factory/stages/command.py:82`) `prepare` returns `RunIntent()` unconditionally;
   the `worktree is None` check lives only in `start` (line 87), which runs after the
   `Dispatch` event (`tick.py:_dispatch`) — so the task gets `attempt + 1`, a run lease and a
   run dir, then a `RunFailed`. Move the same check into `prepare`: when `self.workdir(ctx)` is
   `None`, raise `StageSetupError(ctx.stage.name, "no worktree yet")`. The tick then takes the
   existing `CannotStart` -> `SetupFailed` path (`tick.py:_prepare`/`_fail_setup`): no
   `Dispatch`, `attempt` unchanged, `run` stays null, the empty run dir is removed,
   `stage_attempts[stage]` +1, `last_error` holds the message, backoff/max-attempts apply as for
   other setup failures. Keep the check in `start` as well (cheap guard; re-attach paths).
3. **`plan_tick` (`code-factory tick --dry-run`) matches the real tick on STOP and the daily
   budget.** Real tick (`tick.py:Tick.run`/`_run_locked`): STOP present -> prints
   `tick stopped: STOP present`, exit 0, no decisions; daily spend over `budget_usd.per_day` ->
   every queued task is skipped with reason `daily_budget` and a warning
   `daily budget reached` is logged. `plan_tick` (`operations.py:549`) does neither.
   - STOP: `plan_tick` checks `store.is_stopped()` first (before config load and lock, same
     order as `Tick.run`), logs `tick stopped` with reason `STOP present`, and returns a plan
     flagged stopped (e.g. `TickPlan.is_stopped: bool = False`). `handle_tick`
     (`cli.py:464`) prints exactly `tick stopped: STOP present` and returns 0. The dry run
     writes nothing (no `last_tick_at`, unlike the real tick).
   - Daily budget: the dry run must stay read-only and must not call usage readers, so it uses
     the spend snapshot the last real tick persisted: `store.read_day_spend()`
     (`day_spend.json`). Over budget = record exists, `record.day == day_start(now).date()`
     (UTC), and `is_over_day_budget(record.usd, config)` is true — the same rule as
     `watchdog_checks._day_budget_finding`. Pass the result as `is_day_over_budget` to
     `lifecycle.decide_dispatches`; when true log a warning `daily budget reached` with
     `cost_usd`. A missing file or a record for another day means not over budget. An
     unreadable record (`TaskUnreadableError`) logs a warning `day spend unreadable` with the
     reason and is treated as not over budget; the dry run still prints its decisions, exit 0.
   - The per-task budget is already reported (`decide_dispatches` -> `task_budget`); no change.
4. Update docs that list the field: remove the `verified_base_sha:` line from the `task.yaml`
   example in `docs/design/v0.md` (line 160); amend the L24 D-10 sentence in
   `docs/architecture/decision_log.md` (line 747, "the field is unused (kept in `task.yaml`)")
   to say the field was removed and a null legacy key is accepted and dropped on load.
   Amend the L24 bullet "Dry-run reads no usage" (`decision_log.md` line 928: "so no day-budget
   skip") to: the dry run reads no usage but honours STOP and applies the day-budget skip from
   the last tick's `day_spend.json`. Update `docs/design/v0.md` line 516-517 the same way
   ("reads no usage, writes nothing" stays true; add "honours STOP and the last recorded day
   spend").
5. Resolve the debt item in the same change: `Status: resolved`, `Resolved in: <sha>`,
   `git mv` to `docs/tech_debt/resolved/`, move its row in `docs/tech_debt/INDEX.md` from
   `## Active` to `## Resolved` with the `resolved/` link.

Tests (ship with the change, names fixed so acceptance can run them):
- `tests/test_stage_command.py::test_prepare_without_a_worktree_is_a_setup_error` —
  `prepare(ctx_of(run_dir, None))` raises `StageSetupError` matching `no worktree yet`.
  The existing `test_prepare_has_no_baseline` keeps passing.
- `tests/test_tick_dispatch.py::test_command_stage_without_a_worktree_fails_setup_before_dispatch`
  — a queued task at a command stage with `worktree: None`, one tick: status stays `queued`
  (or `failed` if `max_attempts_per_stage` is 1 in the fixture — assert what the fixture
  config implies), `attempt` unchanged, `run is None`, `stage_attempts[stage] == 1`,
  `last_error` contains `no worktree yet`, no dispatch event in the journal, executor
  `spawn` never called.
- `tests/test_show_and_tick.py::test_tick_dry_run_reports_stop` — STOP present: stdout is
  exactly `tick stopped: STOP present`, exit 0, store byte-identical.
- `tests/test_show_and_tick.py::test_tick_dry_run_skips_on_daily_budget` — today's
  `day_spend.json` over `per_day`: queued tasks print `skip  -  daily_budget`.
- `tests/test_show_and_tick.py::test_tick_dry_run_ignores_day_spend_of_another_day` and
  `::test_tick_dry_run_with_unreadable_day_spend_still_prints_decisions`.
- A `test_models.py` (or `test_task_store.py`) test: a task.yaml with
  `verified_base_sha: null` loads and re-saves without the key; with a non-null value it is
  a load error naming `verified_base_sha`.

## Non-goals

- The dry run does not simulate reconcile, publish/thread gates, the debt feeder, the GSD
  version pin check, or a STOP set mid-tick; it reports decisions from current state only.
- The dry run does not recompute today's spend from usage readers; it may lag the real tick
  by the spend accrued since the last real tick. Documented, accepted.
- No change to the real tick, the lifecycle rules, or other executors.
- No bulk rewrite/migration of existing task.yaml files; they lose the key on their next save.
- Not removing other unused fields or refactoring `plan_tick`/`Tick` into shared code.

## Acceptance checks

Run from the repository root (the task worktree).

1. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && $CF stop >/dev/null 2>&1 && $CF tick --dry-run 2>/dev/null; echo "exit=$?" -> expected: stdout is exactly two lines, `tick stopped: STOP present` then `exit=0`; no line starting with `T-0001`.
2. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && $CF stop >/dev/null 2>&1 && $CF tick --dry-run >/dev/null 2>&1; test -e $S/last_tick_at && echo present || echo absent -> expected: `absent` (the dry run writes nothing even with STOP).
3. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && $CF stop >/dev/null 2>&1 && $CF start >/dev/null 2>&1 && $CF tick --dry-run 2>/dev/null -> expected: stdout is exactly `T-0001  dispatch  discuss  slot_free`.
4. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && printf '{"day":"%s","usd":6.0}' "$(date -u +%F)" > $S/day_spend.json && $CF tick --dry-run 2>$S/err.log; echo "exit=$?"; grep -c "daily budget reached" $S/err.log -> expected: first line `T-0001  skip  -  daily_budget`, then `exit=0`, then a count of 1 or more.
5. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && printf '{"day":"%s","usd":6.0}' "$(date -u -d yesterday +%F)" > $S/day_spend.json && $CF tick --dry-run 2>/dev/null -> expected: stdout is exactly `T-0001  dispatch  discuss  slot_free` (a record of another day is not today's spend).
6. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && printf '{"day":"%s","usd":4.0}' "$(date -u +%F)" > $S/day_spend.json && $CF tick --dry-run 2>/dev/null -> expected: stdout is exactly `T-0001  dispatch  discuss  slot_free` (4 USD is under the 5 USD limit).
7. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && printf 'garbage' > $S/day_spend.json && $CF tick --dry-run 2>$S/err.log; echo "exit=$?"; grep -c "day spend unreadable" $S/err.log -> expected: first line `T-0001  dispatch  discuss  slot_free`, then `exit=0`, then a count of 1 or more.
8. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1; grep -c verified_base_sha $S/T-0001-*/task.yaml -> expected: `0` (a newly created task.yaml has no verified_base_sha key).
9. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && echo "verified_base_sha: null" >> $S/T-0001-*/task.yaml && $CF status 2>/dev/null; $CF hold T-0001 >/dev/null 2>&1; grep -c verified_base_sha $S/T-0001-*/task.yaml -> expected: first line starts with `T-0001 discuss:queued` and no line contains `load error`; last line is `0` (the legacy null key loads and is dropped on the next save).
10. From the repository root run in bash: S=$(mktemp -d) && printf 'target:\n  repo_url: git@github.com:o/r.git\nbudget_usd:\n  per_day: 5\n' > $S/factory.yaml && CF="env -u CODE_FACTORY_TASKS_DIR uv run code-factory --tasks-dir $S" && $CF add "Demo task" >/dev/null 2>&1 && echo "verified_base_sha: abc123" >> $S/T-0001-*/task.yaml && $CF status 2>/dev/null | grep "load error" | grep -c verified_base_sha -> expected: `1` (a non-null legacy value is still rejected, naming the key).
11. From the repository root run in bash: grep -cE "^    verified_base_sha:" src/code_factory/models.py; grep -rn --include=*.py verified_base_sha src | grep -v "^src/code_factory/models.py:" | wc -l -> expected: `0` then `0` (no field declaration; no code outside models.py mentions the key).
12. From the repository root run in bash: grep -c "^verified_base_sha" docs/design/v0.md -> expected: `0` (the task.yaml example no longer lists the field).
13. From the repository root run in bash: uv run pytest -q tests/test_stage_command.py -k "test_prepare_without_a_worktree_is_a_setup_error or test_prepare_has_no_baseline" 2>&1 | tail -1 -> expected: a line starting with `2 passed` and containing no `failed`.
14. From the repository root run in bash: uv run pytest -q "tests/test_tick_dispatch.py::test_command_stage_without_a_worktree_fails_setup_before_dispatch" 2>&1 | tail -1 -> expected: a line starting with `1 passed`.
15. From the repository root run in bash: uv run pytest -q tests/test_show_and_tick.py -k "test_tick_dry_run_reports_stop or test_tick_dry_run_skips_on_daily_budget or test_tick_dry_run_ignores_day_spend_of_another_day or test_tick_dry_run_with_unreadable_day_spend_still_prints_decisions" 2>&1 | tail -1 -> expected: a line starting with `4 passed` and containing no `failed`.
16. From the repository root run in bash: test -f docs/tech_debt/resolved/2026-11-10-phase-3-review-dead-bits.md && test ! -e docs/tech_debt/active/2026-11-10-phase-3-review-dead-bits.md && grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-10-phase-3-review-dead-bits.md && grep -c "(resolved/2026-11-10-phase-3-review-dead-bits.md)" docs/tech_debt/INDEX.md && grep -c "(active/2026-11-10-phase-3-review-dead-bits.md)" docs/tech_debt/INDEX.md -> expected: `1`, `1`, `0` on three lines (debt file moved and marked resolved, INDEX row moved).
17. From the repository root run in bash: make verify; echo "exit=$?" -> expected: last line `exit=0`, and the pytest summary line before it reports `passed` with no `failed`.

## Open questions

**Conflict with a locked decision (confirm at the gate):** L24 says "`tick --dry-run` plans
with no usage read, so no day-budget skip". The backlog item asks for the budget skip. This spec
keeps "no usage read" and changes only "no day-budget skip", by reading the snapshot file the
real tick already writes. Approving this spec approves amending that L24 bullet. Alternatives:
(a) recompute spend via usage readers in the dry run (exact, but breaks "reads no usage");
(b) leave the daily budget out and only add STOP (keeps L24 as is, leaves part of the debt).

Other decisions taken (reviewer may overturn at the gate):
- Legacy key accepted only when null (strict) rather than any value.
- Dry run reads `day_spend.json` (last tick's snapshot) instead of recomputing spend.
