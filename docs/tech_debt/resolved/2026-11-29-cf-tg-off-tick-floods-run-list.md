# cf-tg ends a `stopped` run every minute while the bridge is off, flooding `t3 workflow list`

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0229, commit "fix(cf-tg): end an off tick skipped so it stays out of the run list"
Date: 2026-11-29
Source: cf watcher day pass 2026-11-29T04:38Z
Related files:
- t3/workflows/lib/chat-tick.ts:61
- t3/workflows/lib/chat-tick.ts:93
- t3/workflows/cf-watch.ts:337
- t3/workflows/lib/ports/engine.ts

## Context
With `telegramChatTokenFile` or `telegramOperatorId` unset, every `cf-tg` tick (`every("1 minute")`) returns kind `off` and the body
ends it with `engine.stop(...)` (chat-tick.ts:93). Checked by hand at 04:38Z: `t3 workflow list --json` held 63 `cf-tg` runs, all
`stopped` with "chat bridge off: telegramChatTokenFile, telegramOperatorId not set in alerts.json", the oldest from 03:35Z. That is 1440 runs a
day for a state that does not change and that cf-watch already reports once (`chat-bridge` alert). `cf-watch` ends its no-op passes with
`skip` (cf-watch.ts:337), which run lists leave out; the engine port has no `skip`, so chat-tick cannot do the same.

## Why it matters
The default run list is newest first: cf-tg runs push the cf task runs down, so a reader that takes the first N rows misses live tasks
(the watcher's own pass missed them on 2026-11-29). The journal also grows by one run a minute while the bridge is off.

## Next step
Add `skip` to the engine port (T3 adapter + fake engine) and end an `off` tick with it; keep `stopped` for `broken` and `poll-failed`, which
are worth seeing. Table/scenario test: an off tick ends `skipped`.
