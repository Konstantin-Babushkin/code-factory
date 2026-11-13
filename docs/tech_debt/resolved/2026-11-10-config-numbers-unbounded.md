# factory.yaml numbers have no bounds

Severity: must
Effort: low
Status: resolved
Date: 2026-11-10
Resolved in: T-0016 commit "fix(config): bound attempt, stall, backoff and budget numbers in factory.yaml"
Source: Phase 3 code review 03-REVIEW.md WR-12, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/models.py:228-240 (`max_attempts_per_stage`, `stall_timeout_minutes`, `BackoffConfig`, `BudgetConfig`)

## Context
`max_attempts_per_stage`, `stall_timeout_minutes`, `BackoffConfig.base_seconds` and `max_seconds`, and `BudgetConfig.per_task` and `per_day` accept any number. `max_attempts_per_stage: 0` fails every stage on its first failure, `stall_timeout_minutes: 0` stalls every quiet run, a negative `base_seconds` gives a `not_before` in the past and turns backoff off.

## Why it matters
A typo in the operator's config changes the conveyor's failure behavior silently instead of being refused at load.

## Next step
`Field(ge=1)` on the attempt and timeout fields, `ge=0` on the backoff fields, `gt=0` on the budgets, with a load test per field.
