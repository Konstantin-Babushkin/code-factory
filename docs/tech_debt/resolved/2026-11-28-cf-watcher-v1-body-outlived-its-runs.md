# cf-watcher@1 body kept after its last run ended

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): delete the cf-watcher@1 body and its policy exports (T-0212)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T17:07Z
Related files:
- t3/workflows/cf-watcher.ts:65
- t3/workflows/cf-watcher.ts:18
- t3/workflows/lib/policy.ts:879

## Context
L64 replaced cf-watcher@1 (one agent per tick) with cf-watcher@2; the comment at `cf-watcher.ts:65` says to delete the
v1 body once its live runs end (they end within `WATCHER_AGENT_TIMEOUT`, 15 min). At 17:10Z `t3 workflow list --json`
shows no cf-watcher run of version 1 that is not ended. The body, its imports (`WATCHER_AGENT_TIMEOUT`, `watcherBrief`,
`cut`, `tail`) and `watcherBrief` in policy.ts remain.

## Why it matters
Dead workflow bodies make the file read as if two watcher designs were live, and keep policy exports alive that only
the dead body uses.

## Next step
Delete the cf-watcher@1 `workflow(...)` block and the imports only it uses; drop `watcherBrief`/`WATCHER_AGENT_TIMEOUT`
from policy.ts and their tests if nothing else uses them (`tick.openShift` too, if v2 does not). Confirm first that no
v1 run is unfinished (`t3 workflow list --json`).
