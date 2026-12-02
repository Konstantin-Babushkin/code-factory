# Nothing alerts when the factory container or its host is down

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (21h gap)
Related files:
- t3/workflows/cf-watch.ts:334
- t3/workflows/cf-watcher.ts

## Context
`cf-watch` (every 5 min) and `cf-watcher` (every 20 min) are T3 triggers inside the container they watch. From 2026-11-29T04:55Z to 2026-11-30T02:04Z
no run, trigger or watcher pass happened (container uptime began 02:03:57Z) and no alert went out; the night shift left no trace at all.

## Why it matters
The conveyor is meant to run unattended; the one failure it cannot report is its own absence, and nobody learned of a 21h outage until morning.

## Next step
Decide (operator, new Lxx) on an outside heartbeat: cf-watch pings a dead-man's-switch URL (e.g. healthchecks.io) each tick, or a host timer alerts when
the container is not running. Credential/account step for the human.
