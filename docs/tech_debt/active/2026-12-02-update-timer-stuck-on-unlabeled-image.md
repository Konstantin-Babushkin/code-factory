# Update timer stops for good when the running image has no revision label

Severity: must
Effort: low
Status: active
Date: 2026-12-02
Source: conversation 2026-12-02: PRs #213, #214 and #187 merged, factory-radar did not pick them up
Related files:
- infra/factory/update.sh:179
- infra/factory/update.sh:45

## Context
`update.sh` reads the running container's commit from its image label `org.opencontainers.image.revision`.
When the label is missing (image built outside `make factory.build`, e.g. `docker compose build`, or the image
pruned), it logs `pin: error: image revision unknown` and exits 1 on every 5-minute tick. On 2026-12-02 radar
sat at an old image for hours while `origin/main` was at 30dc0a1; the only signal was a failed systemd unit in
the user journal.

## Why it matters
A merged change (here a Dockerfile/compose change, L79) silently never reaches the container. Nothing in cf
(cf-watch, the watcher) alerts on it, so the operator learns of it only by noticing missing behavior.

## Next step
Treat an unknown pin as "rebuild needed" instead of a hard stop: build `origin/main` and recreate under the
same idle/health/rollback path as a normal update (rollback target: the running image id). Log
`pin: unknown, rebuilding <new>`. Add a case to the update.sh tests. Until then: `make factory.build REF=origin/main && make factory.up` by hand.
