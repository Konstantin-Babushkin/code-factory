# A process an agent detached from its tool call survives the end of its run

Severity: must
Effort: high
Status: active
Date: 2026-12-01
Source: T-0251 (L76)
Related files:
- t3/workflows/lib/run-threads.ts
- t3/workflows/lib/ports/t3mcp.ts
- t3/workflows/prompts/rules.md

## Context
When a cf run ends, `onEnd` ends the agent threads of the run through `t3_thread_interrupt` with `stop` (L76). T3 0.1.12 then kills the
background tasks and children it tracks. A process the agent started detached from its tool call (`setsid nohup cmd &`) is reparented to
init and survives; probed on 2026-12-01, a `setsid nohup sleep` outlived both a step timeout and a cancel. cf has no way to find such a
process: it does not know pids, and killing by pattern could hit another run's process on a shared test stack.

## Why it matters
Such a process can run for as long as the command does (the T-0102 `make verify` ran 40 minutes) and overwrite another run's gate log or
hold the shared test stack. The rule in `prompts/rules.md` forbids detaching but nothing enforces it.

## Next step
Revisit if a stopped run is seen with a surviving process again. Options then: run the agent's shell in its own process group or cgroup
that T3 or cf can signal (a T3 feature request), or have the gate commands cf starts (verify, e2e) record their pid under the run id so
`onEnd` can end exactly those.
