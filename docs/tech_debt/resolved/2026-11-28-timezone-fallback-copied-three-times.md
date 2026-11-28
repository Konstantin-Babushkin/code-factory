# The "format in the alert zone, fall back to the default" code is copied three times

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: refactor(t3): one zone-safe formatter and default zone in lib/zone.ts
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T19:28Z (code review)
Related files:
- t3/workflows/lib/budget.ts:10
- t3/workflows/lib/budget.ts:134
- t3/workflows/lib/watch.ts:16
- t3/workflows/lib/watch.ts:63
- t3/workflows/lib/watch.ts:196

## Context
`DEFAULT_TIMEZONE = "Asia/Singapore"` is declared in both `budget.ts:10` and `watch.ts:16`. Three helpers each build an
`Intl.DateTimeFormat` in the configured zone and catch the RangeError to retry with the default: `localDate`
(`watch.ts:63`), `localMinutes` (`watch.ts:196`) and `dayFormat` (`budget.ts:134`). `dayFormat` also keeps a
module-level mutable `zoneCache` Map, which the coding standard rules out (no mutable globals). Checked by hand with grep.

## Why it matters
A change to the default zone or the fallback rule must be made in three places; the two constants can drift and the
budget day and the alert day would then disagree.

## Next step
One exported helper (zone-safe formatter, default zone constant) in one of the two files, used by all three sites;
drop the cache or make it local to the caller; existing watch and budget tests stay green.
