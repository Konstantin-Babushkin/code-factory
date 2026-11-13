# T-0027 spec: one home for the over-budget comparison

## Goal
The "spent >= limit" rule for `budget_usd.per_task` and `budget_usd.per_day` is written
exactly once, as two methods on `models.BudgetConfig`. `lifecycle._pause_reason` and
`health.is_over_task_budget` / `health.is_over_day_budget` call those methods instead of
comparing inline. Behaviour does not change (still `>=`, `None` limit = never over).

Chosen option (brief offered two): move the predicate into `models` (shape-adjacent).
`lifecycle` may already import `models`, so no import-linter / AST allowlist change, and
`decide_dispatches` keeps its signature, so existing dispatch tests stay untouched.
Rejected: passing a per-task flag set from tick into `decide_dispatches` — larger
signature change and test churn for the same result.

## Changes
1. `src/code_factory/models.py`, class `BudgetConfig`, add:
   - `def is_task_over(self, cost_usd: float) -> bool` -> `self.per_task is not None and cost_usd >= self.per_task`
   - `def is_day_over(self, spend_usd: float) -> bool` -> `self.per_day is not None and spend_usd >= self.per_day`
2. `src/code_factory/lifecycle.py` `_pause_reason`: replace the two lines reading
   `config.budget_usd.per_task` with `if config.budget_usd.is_task_over(task.cost_usd):`.
   Order of checks (day budget, task budget, backoff) unchanged.
3. `src/code_factory/health.py`: keep both public functions with the same signatures
   (callers in `tick.py`, `watchdog_checks.py` unchanged); bodies become
   `return config.budget_usd.is_task_over(cost_usd)` / `return config.budget_usd.is_day_over(spend_usd)`.
4. Tests: add table tests for the two methods in `tests/test_models.py` (create if absent),
   every test function name contains `budget_config`; cover at-limit (True), just under
   (False), and `None` limit (False) for each method.
5. Debt: set `Status: resolved` + fix commit sha in the item, `git mv` it to
   `docs/tech_debt/resolved/`, move its row in `docs/tech_debt/INDEX.md` to the resolved
   section with the new path — same commit as the fix.

## Non-goals
- Changing the boundary (`>` or grace margin).
- Changing `decide_dispatches` signature, tick, watchdog, alerts, or log lines.
- Removing or renaming `health.is_over_task_budget` / `is_over_day_budget`.
- Touching other `>=` comparisons (attempt caps, WIP caps).

## Acceptance checks (run from repo root)
1. `grep -nE 'per_task|per_day|>= *limit' src/code_factory/lifecycle.py src/code_factory/health.py; echo "exit $?"` -> expected: only the line `exit 1` (no matches).
2. `grep -cE 'def is_(task|day)_over\(' src/code_factory/models.py; grep -cE '>= *self\.per_(task|day)' src/code_factory/models.py` -> expected: `2` then `2`.
3. `grep -c 'budget_usd\.is_task_over(' src/code_factory/lifecycle.py; grep -c 'budget_usd\.is_task_over(\|budget_usd\.is_day_over(' src/code_factory/health.py` -> expected: `1` then `2`.
4. `uv run python -c "from code_factory.models import BudgetConfig as B; b=B(per_task=15, per_day=100); print(b.is_task_over(15), b.is_task_over(14.999999), B().is_task_over(1e9), b.is_day_over(100), b.is_day_over(99.99), B().is_day_over(1e9))"` -> expected: `True False False True False False`.
5. `uv run pytest -q -k budget_config` -> expected: summary line `N passed` with N >= 4 and no `failed`.
6. `git diff --stat main -- tests/test_dispatch.py tests/test_tick_budget.py tests/test_health.py` -> expected: empty output (behaviour proven by unchanged existing tests).
7. `test -f docs/tech_debt/resolved/2026-11-09-budget-limit-compare-lives-twice.md && test ! -e docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-budget-limit-compare-lives-twice.md && grep -c 'resolved/2026-11-09-budget-limit-compare-lives-twice.md' docs/tech_debt/INDEX.md` -> expected: `1` then `1`.
8. `make verify; echo "exit $?"` -> expected: last line `exit 0`; pytest summary shows `passed` and no `failed`.

## Open questions
None.
