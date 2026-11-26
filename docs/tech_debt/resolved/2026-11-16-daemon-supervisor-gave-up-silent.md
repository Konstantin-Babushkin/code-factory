# A daemon supervisor that gave up or died is not reported

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: T-0043 (L41, daemon supervisor)
Related files:
- infra/factory/start-daemon.sh
- infra/factory/entrypoint.sh

## Context
L41 supervises `code-factory daemon` and alerts each restart through the restarted
daemon's watchdog. When the supervisor gives up after its restart bound (a crash
loop), or the supervisor process itself dies, no daemon runs, so no watchdog runs
and nothing alerts. Only `docker logs factory` shows `giving up`.

## Why it matters
The conveyor and its alerts go silent together again in the crash-loop case, which
is the case most likely to need the operator.

## Next step
HB-01 external heartbeat: a check outside the daemon (host timer or a second
in-container process with the Telegram token) that alerts when `last_tick_at` is
stale. Revisit on the first observed `giving up` line.
