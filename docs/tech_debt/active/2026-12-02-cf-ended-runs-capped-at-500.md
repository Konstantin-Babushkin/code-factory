# cf ls --all and task-id lookup see only the newest 500 cf-tagged runs

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-12-02
Source: fix for `cf ls` / `cf show` / `cf answer` missing cf runs older than the newest 500 T3 runs
Related files:
- t3/bin/cf/ports/t3.py

## Context
t3 0.1.12 caps every `workflow list` query at its newest 500 rows. `T3Cli.list_runs` now
reads live runs with one query per live status (running, waiting, paused), which stays far
under the cap, and ended runs with one `--tag cf` query. That tag query is still capped: once
there are more than 500 cf-tagged runs, `cf ls --all` and `cf show <T-id>` / `cf answer <T-id>`
miss ended runs older than the newest 500. A run that ended before its `tags` call (the `id`
step) carries no tag and is missed too. On 2026-12-02 there were 153 cf-tagged runs.

## Why it matters
`cf show T-<old>` on an ended task prints "no cf run" once the history passes 500 cf runs.
Live runs are not affected.

## Next step
Revisit when `t3 workflow list --tag cf --json` returns 500 rows: query ended runs per ended
status under the tag (4 x 500), or look the task up by its own tag (`--tag T-NNNN`).
