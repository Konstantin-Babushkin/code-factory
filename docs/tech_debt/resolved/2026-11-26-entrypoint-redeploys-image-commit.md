# Container start redeploys the image's commit over a newer deploy

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0122 commit "fix(infra): container start deploys the image only over no deploy or an older one"
Date: 2026-11-26
Source: T-0105 (lib hot reload)
Related files:
- infra/factory/entrypoint.sh (`make -C /home/factory/code-factory t3.deploy`)
- Makefile (`t3.deploy`)

## Context
The entrypoint runs `make -C /home/factory/code-factory t3.deploy` (the image's commit) before
`t3 serve` on every container start (checked live 2026-11-26). A T3 restart therefore replaces a
newer deploy from `main` with the image's `cf.ts`, `lib/` and prompts.

## Why it matters
A `cf` version that exists only on newer `main` is missing at boot, so its runs are retired until
someone redeploys. Before T-0105 a restart could never load a newer `lib/` either.

## Next step
Deploy from the image only when the volume holds no deploy or an older one: `t3.deploy` writes the
deployed commit and its commit time, the entrypoint compares. Infra change, needs an image rebuild.
