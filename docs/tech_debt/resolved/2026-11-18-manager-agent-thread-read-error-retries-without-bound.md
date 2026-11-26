# A non-transient agent-thread read error makes the manager retry forever

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: re-review of fix wave 2 of the manager agent
Related files:
- src/code_factory/manager_run.py (`_apply_unless_asked`, `RETRIED_APPLY_OUTCOMES`)
- src/code_factory/clients/t3.py (`show`, `_thread_status`)
- tests/test_manager_run.py

## Context
Before an autonomous apply the runner reads the agent thread to see whether it holds an open request. Every
`AgentIDEError` except `ThreadNotFound` is retried on the next run with nothing recorded and no attempt count.
Some errors never clear for a given thread (for example `show` raising "unknown thread status" or "unexpected
output shape"). Then every run logs a warning and skips, no decision is recorded, the manager run stays unreleased
(thread and worktree kept), and the task waits until the human acts. Also untested: the deliberate "thread gone
(ThreadNotFound) means apply" branch.

## Why it matters
AGENTS.md: bounded retries with a persisted attempt count and last error, no zombie loops. The tick-lock precedent
does not fit because a held lock always clears. The watchdog alerts after the 30 minute grace, so the human is told,
and no money or state is corrupted.

## Next step
Retry only `AgentIDEUnavailable` and `AgentIDEOutcomeUnknown`, bounded like `StartFailure` (3 attempts, count and last
error persisted); turn any other `AgentIDEError` into an immediate forced escalate with a fixed reason
("agent thread unreadable: <type>"). Add a test for the gone-thread apply branch.
