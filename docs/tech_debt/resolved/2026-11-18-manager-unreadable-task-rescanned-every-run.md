# Manager rescans an unreadable task on every run

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: review of the manager spike fixes
Related files:
- src/code_factory/manager_run.py (`_record_outcome_isolated`, `_record_outcome`)

## Context
A task whose directory exists but cannot be read (not missing) is rescanned and logs a traceback on every `manager run`. It must not close the decision, because the task may become readable again.

## Why it matters
A permanent read error repeats a traceback every few minutes and hides other log lines.

## Next step
Log a bounded warning: once per task per run, or count the failures on the decision and alarm after a limit.
