# Update timer stops for good when the running image is gone or has no revision label

Severity: must
Effort: high
Status: active
Date: 2026-12-02
Source: conversation 2026-12-02: PRs #213, #214 and #187 merged, factory-radar did not pick them up
Related files:
- infra/factory/update.sh:179
- infra/factory/update.sh:45
- infra/factory/compose.yaml:10

## Context
`update.sh` reads the running container's commit from its image label `org.opencontainers.image.revision`.
When the image is gone it reads nothing and logs `pin: error: image revision unknown` and exits 1 on every 5-minute tick. On 2026-12-02 radar
sat at an old image for hours while `origin/main` was at 30dc0a1; the only signal was a failed systemd unit in
the user journal.

Root cause seen: every instance tags its image `code-factory/factory:dev` (`compose.yaml`). factory-miracare's
build moved the tag, radar's old image was left untagged and then deleted (`docker inspect factory-radar` shows
image `04ea26282612`, `docker image inspect` says "No such image"). The container keeps running on its rootfs,
but its pin is lost.

## Why it matters
A merged change (here a Dockerfile/compose change, L79) silently never reaches the container. Nothing in cf
(cf-watch, the watcher) alerts on it, so the operator learns of it only by noticing missing behavior.

## Next step
Tag the image per instance (`code-factory/factory:<instance>`) so one instance's build never orphans another's
image, and treat an unknown pin as "rebuild needed" instead of a hard stop: build `origin/main` and recreate under the
same idle/health/rollback path as a normal update (rollback target: the running image id). Log
`pin: unknown, rebuilding <new>`. Add a case to the update.sh tests. Until then: `make factory.build REF=origin/main && make factory.up` by hand.
