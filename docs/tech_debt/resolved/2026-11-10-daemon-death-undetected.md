# A dead daemon is not detected or restarted inside the container

Severity: must
Effort: high
Status: resolved
Resolved in: dbb2aa4 (feat(infra): supervise the daemon and record each restart), see L41
Date: 2026-11-10
Source: phase 04 plan 04-04 (daemon scheduler)
Related files:
- infra/factory/entrypoint.sh
- src/code_factory/daemon.py

## Context
The daemon is a background child of the entrypoint (`factory-daemon &`) next to `t3 serve`. If it dies, tick and the watchdog both stop. Nothing inside the container alerts, and `restart: unless-stopped` does not fire because `t3 serve` is still up.

## Why it matters
The conveyor and its own alerts go silent together, with no signal to the operator until someone looks at `status`.

## Next step
HB-01 external heartbeat (an outside check that the watchdog or tick ran recently), or make the daemon a supervised process. Revisit on the first observed daemon death.
