# cf-watcher stop alerts with a long shared prefix collapse into one alert per day

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): key cf-watcher stop alerts on a fingerprint of the whole reason
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T19:28Z (code review)
Related files:
- t3/workflows/lib/watch.ts:85
- t3/workflows/lib/watcher-tick.ts:111

## Context
`watcherStopAlerts` keys an alert by local day plus a slug of the stop reason cut to 40 characters (`watch.ts:85`). The
thread step stops with `cannot tend the watcher thread: <reason>` (`watcher-tick.ts:111`), a 32-character prefix.
Checked by hand: "...: t3 thread start failed: exit 1" and "...: t3 thread send failed ..." both slug to
`cannot-tend-the-watcher-thread-t3-thread`, so the second, different failure on the same day raises no alert.

## Why it matters
The comment promises one alert per reason per day; a new failure class after the first one is silent until the next day.

## Next step
Key on a hash of the full reason (or the slug plus a short hash) instead of a 40-character cut; add a table case with
two reasons that share 40 characters.
