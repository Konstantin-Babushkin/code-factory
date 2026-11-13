# Show agentless stage progress in T3

Date: 2026-11-12
Source: T-0004 dogfood run; the operator saw no progress in T3 during `rebase` and `run_checks`
Related files:
- src/code_factory/clients/t3.py (`send`)
- src/code_factory/tick.py
- src/code_factory/default_pipeline.yaml stages with `kind: rebase` / `kind: command`

## Context
Agent stages (discuss, plan, implement, ai_review, acceptance_run) show up in the task's T3
thread. Agentless stages (`rebase`, `run_checks`) run as local subprocesses and only write
`task.yaml`, `journal.jsonl` and `runs/<n>-<stage>/`. In T3 the task looks idle for minutes,
and the operator has to read the task store or `code-factory status` to see what is running.

Proposal: on each stage transition the runner posts a short status line to the task thread,
e.g. `run_checks started` / `run_checks ok (4m02s)` / `run_checks failed: <first error line>`.

## Why it matters
T3 is the operator's main window into a task. Silent stages look like hangs, so the operator
goes to the shell to check, which is what the conveyor is meant to remove.

## Next step
Decided as L29 (2026-11-12): no status messages. The runner renames the thread
(`NNNN <stage> · <work>`), settles it after a passed stage, marks it unread when a
human is needed and archives it when the task ends, through T3's MCP endpoint with a
self-minted OAuth token. The spike evidence is in L29. Built in T-0009 (`clients/t3.py`
MCP client and token store, a per-task outbox the `tick` drains). The dashboard for
detail lives in `2026-11-12-static-dashboard.md`.
