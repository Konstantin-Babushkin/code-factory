# T-0026 plan: task id, stage and attempt on `turn sent` / `run adopted`

Spec: `.code-factory/T-0026/spec.md`. One commit (fix + tests + debt move).

## Design (fixed, no choices left)
- New frozen dataclass in `src/code_factory/stages/agent_run.py`:
  ```python
  @dataclass(frozen=True)
  class RunLogContext:
      task_id: str
      stage: str
      attempt: int
  ```
  plus `def log_context_of(ctx: StageContext) -> RunLogContext` there
  (`agent_run.py` may import `code_factory.stages.registry`: same package, no
  import-linter contract forbids it, and `registry.py` does not import `agent_run`).
- `send_turn(ide, thread_id, run, message, log: RunLogContext)` and
  `adopt_latest_run(run, state, log: RunLogContext)`: new required last positional arg.
- Both `run adopted` lines and the `turn sent` line use
  `extra={"task_id": log.task_id, "stage": log.stage, "attempt": log.attempt,
  "run_id": run.id, "thread_id": ..., "agent_run_id": ...}` (existing keys and
  values unchanged). Key set and order match `AgentExecutor._log_extra`.
- No behavior change: same returns, same sends.

## Steps
1. `src/code_factory/stages/agent_run.py`: add `from dataclasses import dataclass`,
   import `StageContext` from `code_factory.stages.registry`, add `RunLogContext`
   and `log_context_of`; add the `log` param to `send_turn` and `adopt_latest_run`
   and spread its fields into the three `extra` dicts.
   Check: `uv run mypy src` fails only at the 3 call sites (expected until step 2).
2. Callers:
   - `src/code_factory/stages/agent.py:131` -> `send_turn(self.ide, thread_id, ctx.run, ctx.message, log_context_of(ctx))`
   - `src/code_factory/stages/agent.py:272` -> `adopt_latest_run(ctx.run, state, log_context_of(ctx))`
   - `src/code_factory/stages/rebase.py:74` -> `send_turn(self.ide, thread_id, ctx.run, message, log_context_of(ctx))`
   Import `log_context_of` in both modules' existing `agent_run` import blocks.
   Check: `uv run mypy src` clean; `uv run pytest tests/test_stage_agent.py tests/test_stage_rebase.py -q` all pass.
3. Tests in `tests/test_stage_agent.py` (logger `"code_factory.stages.agent_run"`,
   `caplog.set_level(logging.INFO, logger=...)`; helper `def records(caplog, msg)`
   filtering `r.getMessage() == msg`; assert `vars(r)` fields):
   - `test_start_turn_sent_logs_task_and_stage`: setup as
     `test_start_sends_when_the_thread_still_shows_the_baseline_run`; one `turn sent`
     record; `task_id == TASK_ID`, `stage == STAGE.name`, `attempt == ctx.task.attempt`,
     `run_id == "think:1"`, `thread_id == "thread-1"`, `agent_run_id == "run-1"`.
   - `test_start_run_adopted_logs_task_and_stage`: setup as
     `test_start_adopts_a_run_that_appeared_after_the_baseline`; one `run adopted`
     record with the same task_id/stage/attempt and `agent_run_id == "run-4"`.
   - `test_poll_run_adopted_logs_task_and_stage`: setup as
     `test_poll_adopts_the_latest_run_when_start_returned_no_run_id`; one `run adopted`
     record with task_id/stage/attempt and `agent_run_id == "run-5"`.
   Check: acceptance 1 -> `3 passed, ... deselected`.
4. Test in `tests/test_stage_rebase.py`:
   - `test_conflict_turn_sent_logs_task_and_stage`: `RebaseExecutor(idle_ide(), conflicting("a.py")).start(ctx_of(tmp_path))`
     with caplog INFO on `"code_factory.stages.agent_run"`; one `turn sent` record with
     `task_id == "T-0001"`, `stage == STAGE.name`, `attempt == ctx.task.attempt`,
     `thread_id == "thread-1"`.
   Check: acceptance 2 -> `1 passed, ... deselected`.
5. Debt bookkeeping:
   - edit `docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md`: `Status: resolved`,
     add line `Resolved in: T-0026 commit "fix(stages): log task id and stage on turn sent and run adopted"`
     (repo precedent; a sha cannot name its own commit).
   - `git mv` it to `docs/tech_debt/resolved/`.
   - `docs/tech_debt/INDEX.md`: delete the Active row (line with `active/2026-11-09-agent-run-logs-lack-task-id.md`),
     add `- [nice] [send_turn and poll adoption logs carry no task id or stage](resolved/2026-11-09-agent-run-logs-lack-task-id.md)`
     as the first row under `## Resolved`.
   Check: acceptance 3 -> `1`; acceptance 4 -> `0`.
6. Gate and commit: `make verify; echo "exit=$?"` -> `exit=0` (acceptance 5). Commit all
   of the above as one commit:
   `fix(stages): log task id and stage on turn sent and run adopted`.

## Rollback
Code-only log change: `git revert <commit>` restores the old signatures, the debt
file and the INDEX row together. No task state or git-state paths touched.
