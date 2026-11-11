# The factory image has no code-factory, and `make factory.daemon` discards daemon logs

Severity: must
Effort: low
Status: active
Date: 2026-11-11
Source: phase 4 live UAT (04-UAT.md), recreating the `factory` container
Related files:
- infra/factory/Dockerfile
- infra/factory/entrypoint.sh
- Makefile (`factory.daemon`)
- infra/factory/start-daemon.sh

## Context
- `code-factory` is not in the image and no repo command installs it. Recreating the container (`make factory.up` after an image rebuild) removes it, and `factory-daemon` then exits 0 with "code-factory is not installed". UAT worked around it with `uv build --wheel`, `docker cp` and `uv tool install`.
- `make factory.daemon` runs `docker exec -d`, which discards stdout. The `daemon started` / `daemon job finished` lines reach `docker logs factory` only for the daemon the entrypoint starts, not for the one the Makefile starts.
- `init` writes `prices: {}`; `tick` then refuses with "no price in factory.yaml prices for model(s)". The refusal is logged by the daemon, nothing alerts on it before `tick_silent` fires 15 minutes later.

## Why it matters
A rebuilt container silently runs without a conveyor or alerting, and the operator sees no daemon output where the docs say to look.

## Next step
Install code-factory in the image (or add a `make factory.install`), make `factory.daemon` log to the container's stdout (`/proc/1/fd/1`), and have `init` fail or warn on empty prices.
