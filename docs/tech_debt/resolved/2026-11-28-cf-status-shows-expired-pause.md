# `cf status` reports an expired pause as live

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: cf4e12d
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T17:07Z
Related files:
- t3/bin/cf/pause.py:29
- t3/bin/cf/cli.py:100
- t3/workflows/lib/policy.ts:269

## Context
`format_pause_line` prints `paused until <until>  <reason>` for any `cf/pause` key it finds and never compares `until`
with now. The key stays in the store after it expires (`cf unpause` is the only delete). At 17:07Z `cf status` printed
`paused until 2026-11-28T12:15:57...  factory-update`, five hours after the pause ended; the workflow itself treats a past
`until` as no pause (`policy.ts:269`, `Math.max(0, ...)`).

## Why it matters
The operator and the watcher read `cf status` to decide whether the conveyor is stopped. An expired pause shown as live
leads to wrong calls (waiting on a pause that is over, or skipping a retry). The watcher log already had to note
"factory-update expired 12:15:57Z" by hand on several passes.

## Next step
Pass `ctx.now()` into `format_pause_line` and print `pause expired <until>  <reason>` (or `not paused`) when `until` is
in the past; table-test past, future and missing `until`.
