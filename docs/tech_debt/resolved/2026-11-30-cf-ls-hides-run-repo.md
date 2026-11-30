# `cf ls` prints no repo, so per-repo checks guess from titles

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: feat(cf): show the run repo in cf ls (T-0241)
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30
Related files:
- t3/bin/cf/ports/t3.py:29
- t3/bin/cf/model.py:7
- t3/bin/cf/runs.py:33
- .ai_skills/watcher/SKILL.md (feeder rule, L65)

## Context
`t3 workflow list --json` gives each cf run `tags` such as `["cf", "enji-guard-radar", "T-0235", "debt"]`, but `parse_run` drops
`tags`, `Run` has no repo, and `format_run_line` prints id, version, status, detail and title only.

## Why it matters
The watcher's feeder rule is per repo ("the repo has no live run"), and the operator reads `cf ls` across two repos; both infer the
repo from the title or a `cf show`, which is slow and error-prone.

## Next step
Parse `tags` into `Run.repo` (second tag after `cf`, `None` when absent) and print it as a column in `cf ls`; table tests in
`tests/` for the parse and the line format.
