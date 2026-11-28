# A failing cf-watcher tick never raises an alert

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: 2430d8f2b3fea50e824be928007bf116321f3f45
Date: 2026-11-28
Source: cf watcher, day shift 2026-11-28 (feeder empty, code review)
Related files:
- t3/workflows/cf-watch.ts:267
- t3/workflows/cf-watcher.ts:67
- t3/workflows/cf-watcher.ts:68
- t3/workflows/cf-watcher.ts:79

## Context
cf-watcher ends a broken tick as `stopped` with the reason ("cannot read the shift: ...", "watcher agent failed: ...",
cf-watcher.ts:67-79) so it never pauses. cf-watch reads only `runs({ workflow: "cf" })` (cf-watch.ts:267), so its
stopped-run alert (cf-watch.ts:154) never sees a cf-watcher run.

## Why it matters
A bad `watcher.json`, a wrong model id or an agent that always fails stops every tick, and nobody hears of it: the
conveyor loses its watcher silently, exactly when no human is around.

## Next step
Alert on a cf-watcher run stopped with any reason other than `NO_OPEN_SHIFT`, once per reason per day (not per tick),
with the decision as a pure function in lib/watch.ts and a table test.
Since cf-watcher@2 (L64) a tick also ends `stopped` with `thread <id> is in a turn; no wake sent` while a human chats with the watcher or a
wake still runs: that is normal and must not alert; match on the other reasons, not on `stopped` alone.
