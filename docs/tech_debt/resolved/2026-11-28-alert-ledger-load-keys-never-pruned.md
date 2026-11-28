# The cf-watch `load/` ledger keys are never pruned

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): prune the cf-watch load ledger keys the log scan can no longer see
Date: 2026-11-28
Source: T-0205 (pruning the run/ and image/ once keys)
Related files:
- t3/workflows/cf-watch.ts
- t3/workflows/lib/watch.ts

## Context
`loadAlerts` writes `cf/alerts/load/<file>/<reason>` through `pass.once` and nothing deletes it. T-0205 pruned the
`run/` and `image/` keys only: a `load/` key can fire again whenever the log scan (since the previous pass minus
`LOAD_SCAN_OVERLAP_MS`) sees the same failure, so its safe age depends on how long cf-watch can be down.

## Why it matters
One key per distinct load failure, forever. Far slower growth than the commit-driven image keys.

## Next step
Prune a `load/` key once its recorded timestamp (the value starts with the ISO time of the alert) is older than the
log retention, as a case of `prunableLedgerKeys` with a table test.
