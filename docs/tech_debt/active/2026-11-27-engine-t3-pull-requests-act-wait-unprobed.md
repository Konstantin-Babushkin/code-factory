# ports/engine-t3.ts: T3.pullRequests.act and wait are never run by a test, only by real pipeline runs

Severity: nice
Effort: high
Status: active
Date: 2026-11-27
Source: T-0173 (resolved 2026-11-27-engine-t3-runtime-behaviour-unchecked)
Related files:
- t3/workflows/lib/ports/engine-t3.ts
- t3/tests/live/engine-scene.ts
- t3/tests/live/engine-probe.ts
- docs/design/cf-ports.md

## Context
The `engine` scene of `make contract.live` runs the engine adapter in a probe workflow on a throwaway second T3 server: step, store, `stepTry`, wait with a timeout, `signalAll`, `runs`, `title`, `tags`. It does not call `pullRequests.act` (`ready`, `merge`, `close`, `revert`) or `pullRequests.wait` with `until: "checks"`, because both need a real pull request and `act` writes to GitHub. Replay of a run after a restart of the T3 server is not exercised either.

## Why it matters
A T3 bump that changes what `act` or `wait` accepts or returns shows up in the pipeline's first merge or checks wait after the upgrade, not in `make verify` or `make contract.live`.

## Next step
Extend the probe with a `waitForChecks` on a PR of `code-factory-smoke` (read-only, `until: "checks"`, short timeout) when the smoke repo config is present; `act` stays with the `github` scene's round trip (its `ready`/`merge` could be driven through the probe). Revisit at the next T3 pin bump.
