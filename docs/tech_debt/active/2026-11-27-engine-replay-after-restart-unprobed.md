# ports/engine-t3.ts: a run's replay after a restart of the T3 server is never run by a test

Severity: nice
Effort: high
Status: active
Date: 2026-11-27
Source: T-0177 (resolved 2026-11-27-engine-t3-pull-requests-act-wait-unprobed)
Related files:
- t3/workflows/lib/ports/engine-t3.ts
- t3/tests/live/engine-scene.ts
- t3/tests/live/engine-probe.ts
- docs/design/cf-ports.md

## Context
The `engine` and `github` scenes of `make contract.live` run the engine adapter in probe workflows on a throwaway second T3 server, each run start to end in one server process. Neither stops the server in the middle of a run and starts it again, so what the journaled `step`, `stepTry`, `store` and `wait` return when the body replays from the top is checked only by the fake of the T3 globals and by real pipeline runs.

## Why it matters
A T3 bump that changes how a replay reads the journal shows up in an in-flight pipeline run after the upgrade, not in `make verify` or `make contract.live`. The pipeline's invariant (every step is replay-safe) rests on that behaviour.

## Next step
Extend the `engine` scene: a probe run with a `wait` on a channel, the throwaway server stopped and started on the same `--base-dir`, then the channel signalled and the run judged (the earlier steps not run twice, the result complete). Revisit at the next T3 pin bump.
