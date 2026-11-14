# send_turn and poll adoption logs carry no task id or stage

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0026 commit "fix(stages): log task id and stage on turn sent and run adopted"
Date: 2026-11-09
Source: plan 03-03 (stages/agent_run.py)
Related files:
- src/code_factory/stages/agent_run.py (send_turn, adopt_latest_run)

## Context
The plan fixed the `send_turn(ide, thread_id, run, message)` signature, which holds no
task id or stage. Its `run adopted` and `turn sent` lines therefore log only `run_id`
(the lease key, which contains the stage), `thread_id` and `agent_run_id`. The executor
lines (`thread started`, `thread adopted`, `nudge sent`) do carry `task_id` and `stage`.

## Why it matters
Correlating a `turn sent` line to a task needs the thread id or the journal. No
state risk; only slower triage.

## Next step
When plan 03-06 reuses `send_turn` for the rebase executor, move these two log lines
to the callers (they know the task) or pass a small typed log-context argument.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
