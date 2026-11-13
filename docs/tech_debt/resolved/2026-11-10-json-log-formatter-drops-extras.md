# JSON log formatter drops extras outside LOG_FIELDS

Severity: must
Effort: low
Status: resolved
Resolved in: T-0017 commit "fix(logs): emit worktree and git context keys in JSON logs"
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md IN-01, partly fixed by plan 03-16 (`traceback` key)
Related files:
- src/code_factory/cli.py:46-91 (`JsonLogFormatter`, `LOG_FIELDS`)
- src/code_factory/stages/worktree.py:13
- src/code_factory/stages/agent.py:232
- src/code_factory/clients/git.py:80

## Context
`JsonLogFormatter` emits only the keys in `LOG_FIELDS`. Plan 03-16 added the `traceback` key, but extras such as `worktree`, `path`, `base_ref` and `base_sha` are still dropped, so "verifier worktree left behind" logs no path and does not meet the reproduce-context rule.

## Why it matters
The operator cannot find the leftover worktree from the log line that reports it.

## Next step
Emit every non-standard `record.__dict__` key (with `default=str`) instead of the allow-list, keeping redaction on the values. Or add the missing keys to `LOG_FIELDS` one by one. Revisit with the first leftover worktree the operator has to find by hand.
