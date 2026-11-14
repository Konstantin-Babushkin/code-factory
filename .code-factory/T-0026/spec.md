# T-0026 spec: `turn sent` / `run adopted` logs carry task id and stage

## Goal
Every `turn sent` and `run adopted` log record emitted from
`src/code_factory/stages/agent_run.py` (`send_turn`, `adopt_latest_run`) carries
`task_id`, `stage` and `attempt` as record attributes (`extra`), with the same values
the executor lines (`thread started`, `thread adopted`, `nudge sent`) use:
`ctx.task.id`, `ctx.stage.name`, `ctx.task.attempt`. The existing attributes
`run_id`, `thread_id`, `agent_run_id` stay, with unchanged values.

Callers today (verified):
- `AgentExecutor.start` -> `send_turn` (src/code_factory/stages/agent.py:131)
- `AgentExecutor._poll_thread` -> `adopt_latest_run` (agent.py:272)
- `RebaseExecutor.start` -> `send_turn` (src/code_factory/stages/rebase.py:74)

## Design (recommended, per the debt item's "small typed log-context argument")
- Add a small frozen typed value in `agent_run.py`, e.g.
  `@dataclass(frozen=True) class RunLogContext: task_id: str; stage: str; attempt: int`
  (name free). `send_turn` and `adopt_latest_run` take it as a required argument and
  spread it into the `extra` of both lines.
- Each caller builds it from its `StageContext`. No `Any`, no `dict[str, Any]`;
  mypy strict and import-linter must keep passing (do not make `agent_run.py` import
  `stages.registry` if a contract forbids it).
- Alternative allowed: move the two log lines to the callers, provided the
  observable records below are identical. Do not do both.
- Lifecycle behavior (what is sent, what is adopted, lease updates) does not change.

## Tests to add (exact names, so the checks can select them)
In `tests/test_stage_agent.py`, each using `caplog` at INFO on the agent_run logger:
1. `test_start_turn_sent_logs_task_and_stage` — thread at baseline run, start sends;
   exactly one `turn sent` record; its `task_id`, `stage`, `attempt` equal the ctx
   task id, stage name, attempt; `run_id`, `thread_id`, `agent_run_id` still present
   with the lease id, thread id and the new run id.
2. `test_start_run_adopted_logs_task_and_stage` — run newer than baseline; one
   `run adopted` record with the same three attributes.
3. `test_poll_run_adopted_logs_task_and_stage` — poll with `agent_run_id=None` adopts;
   one `run adopted` record with the same three attributes.
In `tests/test_stage_rebase.py`:
4. `test_conflict_turn_sent_logs_task_and_stage` — conflicting rebase start; one
   `turn sent` record with `task_id`, `stage`, `attempt` of the rebase ctx.

## Debt bookkeeping (same commit as the fix)
Set `Status: resolved`, add `Resolved in: <sha>`, `git mv`
`docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md` into
`docs/tech_debt/resolved/`, move its row in `docs/tech_debt/INDEX.md` to Resolved.

## Non-goals
- No change to other log lines, log format, logging config or journal.
- No change to stage lifecycle, lease fields, or `AgentIDE` port.
- No refactor of the two `_log_extra` helpers into a shared one.

## Acceptance checks
1. `uv run pytest tests/test_stage_agent.py -q -k "logs_task_and_stage" 2>&1 | tail -1 | grep -cE '^([3-9]|[1-9][0-9]+) passed'` -> expected: `1`
2. `uv run pytest tests/test_stage_rebase.py -q -k "turn_sent_logs_task_and_stage" 2>&1 | tail -1 | grep -cE '^[1-9][0-9]* passed'` -> expected: `1`
3. `test -f docs/tech_debt/resolved/2026-11-09-agent-run-logs-lack-task-id.md && test ! -e docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-agent-run-logs-lack-task-id.md` -> expected: `1`
4. `grep -c 'active/2026-11-09-agent-run-logs-lack-task-id' docs/tech_debt/INDEX.md` -> expected: `0`
5. `make verify; echo "exit=$?"` -> expected: last line `exit=0`

## Open questions
None.
