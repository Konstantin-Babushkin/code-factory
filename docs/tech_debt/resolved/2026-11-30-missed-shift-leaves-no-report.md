# A shift whose thread never ran leaves no log and so never gets a report

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0249
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (night 2026-11-29 missing while the host was down)
Related files:
- .ai_skills/watcher/SKILL.md:108

## Context
The report rule writes a report only for "an ended shift with a log and no report". The night shift 2026-11-29 had no thread (the machine was
down 2026-11-29T04:55Z to 2026-11-30T02:04Z), so it has no log and no report key; only the day report mentions it.

## Why it matters
A morning reader listing `cf/watcher/report/` sees no trace of the missed shift.

## Next step
The first pass of a shift also writes `{"shift":..,"date":..,"did":[],"open":["no watcher thread ran"],"forTheHuman":[]}` for each ended
shift since the last report that has no log.
