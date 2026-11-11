# The debt feeder keeps feeding after debt tasks fail

Severity: must
Effort: low
Status: active
Date: 2026-11-11
Source: phase 04 code review WR-07, confirmed by the phase 04 security audit (residual on T-04-03-03)
Related files:
- src/code_factory/debt_feeder.py

## Context
A `failed` debt task is not conveyor work, so the next idle tick feeds the next backlog item. If failures are systemic (bad prompt, broken verify command), the feeder burns the backlog and the daily budget one failed task at a time. Oversized or skipped items log a warning on every tick.

## Why it matters
Paid-API spend and one alert per failed task, bounded only by the per-day budget.

## Next step
Stop feeding while any debt-kind task is `failed` or `blocked`, or after N consecutive failures; log an oversized item once. Test with a failed debt task in the store.
