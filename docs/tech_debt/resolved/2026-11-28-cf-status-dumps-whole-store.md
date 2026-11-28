# `cf status` prints the whole `cf/` store, alert ledger included

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): cf status prints only the pause and the holds
Date: 2026-11-28
Source: cf watcher, day shift 2026-11-28 (feeder empty, code review)
Related files:
- t3/bin/cf/cli.py:151

## Context
`cmd_status` prints `ctx.t3.store_text("cf/")` verbatim before the holds. That prefix holds the cf-watch ledger
(`cf/alerts/*`, 88 keys on 2026-11-28) and the watcher shift logs (`cf/watcher/*`). On 2026-11-28 `cf status`
printed about 38 KB, the pause and holds buried among `cf/alerts/image/<sha>` lines.

## Why it matters
`cf status` is the operator's and the watcher's look at the pause and holds (`.ai_skills/watcher/SKILL.md` step 1);
the useful lines are lost in the dump.

## Next step
Print only `cf/pause` and the holds (and a count of open alert keys if wanted); keep the raw dump behind
`t3 workflow store list cf/`.
