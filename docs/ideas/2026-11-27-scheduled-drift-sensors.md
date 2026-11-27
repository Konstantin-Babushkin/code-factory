# Scheduled drift sensors feed the debt queue

Date: 2026-11-27
Source: Fowler "Harness engineering" (continuous drift sensors outside the change lifecycle)
Related files:
- t3/workflows/cf.ts (`cf-debt`, hourly)
- docs/tech_debt/active/

## Context
Our sensors run only inside a task (`make verify`). The article schedules dead-code detection,
test-quality analysis (mutation score trend) and dependency scans on their own, so drift shows up
without a feature touching the code.

## Why it matters
Gives `cf-debt` real work when the queue is empty, from measured drift instead of agent opinion.
Risk: an automatic writer into `docs/tech_debt/active` is a second writer and needs dedupe; same
open question as `2026-11-10-failure-to-debt-task-loop.md`.

## Next step
Revisit with the failure-to-debt loop: one decision on who may file debt items automatically,
then add sensors one by one (dependency audit first, it already exists as `npm audit`).
