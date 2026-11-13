---
phase: quick-261113-b2y
plan: 01
subsystem: stages
tags: [logging, agent_run, tech-debt]
requires: []
provides:
  - "turn sent / run adopted records carry task_id, stage, attempt"
affects: [src/code_factory/stages]
key-files:
  modified:
    - src/code_factory/stages/agent_run.py
    - src/code_factory/stages/agent.py
    - src/code_factory/stages/rebase.py
    - tests/test_stage_agent.py
    - tests/test_stage_rebase.py
    - docs/tech_debt/INDEX.md
  moved:
    - docs/tech_debt/resolved/2026-11-09-agent-run-logs-lack-task-id.md
decisions:
  - "RunLogContext frozen dataclass built by log_context_of(ctx) passed as required last arg to send_turn and adopt_latest_run"
metrics:
  duration: ~25m
  tasks: 3
  files: 8
  completed: 2026-11-13
status: complete
actuals:
  tasks: 3
  commits: 1
plan_head_before: 8011a7d909bff7e9dff0f07fdb62961a45d8139a
plan_head_after: 0287075c564645cb13302f117d9e932b8a7f6e39
commits: 1
---

# Quick 261113-b2y: log task id and stage on turn sent / run adopted

`send_turn` and `adopt_latest_run` now take a required `RunLogContext(task_id, stage, attempt)` built by `log_context_of(ctx)`; all three `extra` dicts emit task_id, stage, attempt, run_id, thread_id, agent_run_id (same key order as `AgentExecutor._log_extra`).

## Commit
- 0287075 `fix(stages): log task id and stage on turn sent and run adopted`

## Tests
Four caplog tests added (3 in test_stage_agent.py, 1 in test_stage_rebase.py), seen red before the code change, green after.
`make verify` exit=0 (2442 passed, 6 deselected). Acceptance checks 1-4 print 1, 1, (file move ok), 0.

## Debt
`docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md` set to resolved, moved to resolved/, INDEX row moved. No new debt filed.

## Deviations from Plan
None - plan executed as written.

## Known Stubs
None.

## Self-Check: PASSED
