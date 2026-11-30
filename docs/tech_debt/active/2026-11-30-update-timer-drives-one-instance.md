# The update timer and plain `make factory.*` drive only `DEFAULT_INSTANCE := radar`

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (operator added instance `miracare`, stopped radar development)
Related files:
- Makefile:68
- Makefile:114
- docs/guides/factory-container.md:48

## Context
`DEFAULT_INSTANCE` is hard-coded to `radar`; `factory.update` (the host timer, every 5 min) acts on that one instance. A second instance
(`miracare`, created 2026-11-30) gets no automatic image update or root sync; only `make factory.* INSTANCE=miracare` by hand reaches it.

## Why it matters
The new project's container runs an image that drifts behind origin/main until someone rebuilds it by hand (the 2026-11-29 image was 26
commits behind for the same reason on one instance).

## Next step
Decide (operator, Lxx amending L46/L52): the timer loops over every `instances/*/.env`, or the default moves to the active project. Then a
fake-host test per instance.
