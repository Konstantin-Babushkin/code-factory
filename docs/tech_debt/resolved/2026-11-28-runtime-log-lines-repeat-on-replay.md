# Runtime log lines repeat on every replay of a cf run

Severity: nice
Effort: low
Status: resolved
Resolved in: fix(t3): say each runtime log line once per real step run, not once per replay
Date: 2026-11-28
Source: L61 live test on the spike instance (2026-11-28)
Related files:
- t3/workflows/lib/pipeline.ts:482
- t3/workflows/lib/pipeline.ts:532

## Context
`sayRuntime` (pipeline.ts:482) logs with `e.logInfo` from the workflow body, outside the journaled step whose
result it reports. The body replays from the top after every wait or restart, so each replay logs the
journaled outcome again. On spike, run T-0102 logged `plan ready` / `start started` six times (log ids #11626,
#14225, #16393, #17490, #20180) while the daemon saw one `runtime: start ... started`.

## Why it matters
An operator reading the server log cannot tell a replay from a second start; counting stacks from the log is
wrong. It already cost a false suspicion of a double start during the live test.

## Next step
Log the runtime lines only when the step ran for real (inside the step, or behind the engine's
"is replaying" signal if it has one), with a fake-engine scenario that replays a run and asserts one line per
real start.
