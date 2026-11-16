# The over-budget comparison lives in lifecycle and in health

Severity: nice
Effort: low
Status: resolved
Date: 2026-11-09
Resolved in: T-0027 commit "refactor(budget): keep the over-budget comparison on BudgetConfig"
Source: plan 03-02 (budget skips in `decide_dispatches`, predicates in `health`)
Related files:
- src/code_factory/lifecycle.py (`_pause_reason`: `task.cost_usd >= config.budget_usd.per_task`)
- src/code_factory/health.py (`is_over_task_budget`, `is_over_day_budget`)

## Context
`lifecycle` may not import `health` (its AST allowlist and the pure-core split keep the two modules independent), so the per-task limit check exists twice: inline in the dispatch decision and as `health.is_over_task_budget` for the tick that raises `BudgetExceeded`. Both use `>=` today.

## Why it matters
If the boundary rule changes (for example `>` or a grace margin) one copy can be missed and a task is skipped at dispatch but not failed, or the reverse.

## Next step
Revisit when plan 03-11 wires the budget checks into tick: either move the predicate into `models` (shape-adjacent) or have tick pass an `is_over_task_budget` flag per task into `decide_dispatches`, as it already does for the day budget.
