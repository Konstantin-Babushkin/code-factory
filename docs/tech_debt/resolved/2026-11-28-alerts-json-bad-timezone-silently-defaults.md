# A mistyped timezone, workHours or reminderEvery in alerts.json falls back to the default silently

Severity: must
Effort: low
Status: resolved
Resolved in: fix(t3): alerts.json timezone, workHours and reminderEvery that fail their check are reported, not swallowed
Date: 2026-11-28
Source: night debt audit 3 (read of lib/watch.ts and lib/budget.ts)
Related files:
- t3/workflows/lib/watch.ts:38
- t3/workflows/lib/watch.ts:75
- t3/workflows/lib/watch.ts:83
- t3/workflows/lib/watch.ts:90
- t3/workflows/lib/budget.ts:134
- t3/workflows/lib/spend.ts:31
- t3/tests/budget.test.ts:148

## Context
`alertSettings` (watch.ts:38) accepts any non-empty string as `timezone`. An unknown zone such as
`Europe/Berln` is only caught later, inside `localMinutes` (watch.ts:90) and `dayFormat`
(budget.ts:134), which both swallow the `RangeError` and use `Asia/Singapore`. `parseEvery`
(watch.ts:75) and `parseWorkHours` (watch.ts:83) do the same for a malformed `reminderEvery` or
`workHours`. No branch logs, alerts or reports that the operator's value was replaced; the test at
budget.test.ts:148 pins the silent fallback as intended.

## Why it matters
The same `timezone` decides the cf-watch work hours and the local day of the per-day USD limit
(spend.ts:31, L55). A typo moves the reminder window and the budget day boundary by hours, and
nothing tells the operator why alerts arrive at night or the day limit resets at the wrong time.

## Next step
Validate the three fields once in `alertSettings` (zone via a guarded `Intl.DateTimeFormat`, the two
text fields via the existing regexes) and return the rejected field names next to the settings; have
cf-watch log them and send one alert per changed set through the existing ledger. Table tests for
each rejected field; keep the runtime fallbacks.
