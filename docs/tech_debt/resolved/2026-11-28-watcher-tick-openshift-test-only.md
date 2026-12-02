# `WatcherTick.openShift` is public only for a test since cf-watcher@1 was deleted

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: refactor(t3): make WatcherTick.openShift internal to createWatcherTick (T-0215)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T19:28Z (code review, after T-0212)
Related files:
- t3/workflows/lib/watcher-tick.ts:51
- t3/tests/watcher-tick.test.ts:160

## Context
`createWatcherTick` returns `openShift` next to `body`; its only production caller was the cf-watcher@1 body, which
T-0212 deleted. Now only `body` uses it in code, and `watcher-tick.test.ts:160` calls it directly.

## Why it matters
A port that exposes an internal step for a test invites a second caller and pins a private shape in tests; the
behaviour is already reachable through `body`.

## Next step
Make `openShift` internal to `createWatcherTick`, move its test cases onto `body` (same stop reasons), and drop the
field from `WatcherTick`.
