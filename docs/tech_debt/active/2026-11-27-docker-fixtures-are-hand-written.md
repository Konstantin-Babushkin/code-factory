# The Docker daemon outputs of the runtime port fixtures are hand-written

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-27
Source: T-0174 (L61 task 2, the product runtime port)
Related files:
- t3/tests/fixtures/docker/README.md
- t3/tests/fakes/docker.ts
- t3/workflows/lib/ports/runtime.ts
- t3/tests/live/record.ts

## Context
The factory container has no Docker daemon. `compose config --format json` and the "no daemon" error were recorded from the
pinned CLI and Compose plugin (`make contract.record RECORD=docker`). Everything that needs a daemon is written by hand from
Docker's documentation and marked `ASSUMPTION` in `t3/tests/fixtures/docker/README.md`: `compose ls`, `network ls`, the progress
and failure of `up --wait`, the daemon's text for `network connect/disconnect` of an already-joined or not-joined container, and
`down` with a network still in use. The adapter parses defensively (unknown fields ignored, a missing one named) and matches the
`network connect/disconnect` sentences by text, so a wrong guess fails visibly, not wrongly; but the contract suite passes against
what we believe Docker prints, not against what it prints.

## Why it matters
The runtime port is not used by the pipeline yet. When a later task wires it, a wrong ASSUMPTION is a failed live check or a stack
that is not stopped. The `docker` live scene (`make contract.live SCENES=docker`) would show it, but only on a Docker host.

## Next step
Trigger: a Docker host is available (the operator's `spike` instance). Run `make contract.live SCENES=docker`; then record the
daemon outputs there (extend `recordDocker` in `t3/tests/live/record.ts` to run a throwaway stack, a connect twice, a disconnect
twice, a failing `up --wait`, and `up --wait` on a service that exits 0), replace the hand-written files, and delete the `ASSUMPTION`
rows of the README that were confirmed.
