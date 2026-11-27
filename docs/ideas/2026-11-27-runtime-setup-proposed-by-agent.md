# An agent proposes a repo's runtime setup, the developer confirms it once

Date: 2026-11-27
Source: L61 ("Setup"), split out of L61 task 3 (T-0176)
Related files:
- docs/architecture/decision_log.md (L61)
- docs/guides/t3-workflows.md ("Runtime check")
- t3/workflows/lib/policy.ts (`runtimeConfig`, the Compose model checks)
- t3/workflows/lib/ports/runtime.ts (`describe`)
- t3/bin/cf/ (`cf init`)

## Context

L61 says: cf uses the project's own Compose setup; an ambiguous one (several Compose files or
profiles, several candidate services, no readiness signal) is proposed by an agent, confirmed
once by the developer and saved in `config/repos/<repo>.json`. What is built is the second half
only: the `runtime` block is written by hand, and an incomplete or invalid block stops the run.
Nothing proposes a setup and nothing guesses one.

A possible shape, not decided:

- `cf runtime propose <repo>` starts a small workflow of its own (not a step of the cf pipeline).
- A pure function decides whether the setup is unambiguous from the described Compose model: one
  Compose file with a standard name, one service with a healthcheck, no profile. Then the block is
  written without an agent.
- Otherwise an agent reads the repo (Compose files, profiles, README) and returns a block with its
  reasons. cf validates it (`runtimeConfig`, the model checks, the isolation conflicts) and asks
  the developer: approve, revise with a note, close. Approve writes the block, `enabled: true`.
- Open: who may write a repo config (today `cf init` and the operator), and whether a workflow
  step may.

## Why it matters

Adding a repo with a non-trivial Compose setup needs the developer to know the block's fields and
the project's Compose layout. The proposal turns that into one confirmation. Without it the
feature works, but only for repos someone configured by hand.

## Next step

Revisit when the L61 live test on the `spike` instance has passed (the block's fields may change
with what it finds) and a second real repo is about to get the runtime switch. The flow needs a
Docker host: `describe` is unavailable without a daemon.
