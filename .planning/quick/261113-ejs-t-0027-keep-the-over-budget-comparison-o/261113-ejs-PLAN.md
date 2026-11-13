---
phase: quick-261113-ejs
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/code_factory/models.py
  - src/code_factory/lifecycle.py
  - src/code_factory/health.py
  - tests/test_models.py
  - docs/tech_debt/INDEX.md
  - docs/tech_debt/resolved/2026-11-09-budget-limit-compare-lives-twice.md
files_deleted:
  - docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md
autonomous: true
---

Approved code-factory plan for T-0027, copied verbatim. Plan check (validate mode, inline):
every spec acceptance check maps to a step (C1/C3 -> steps 3-4, C2/C4 -> step 1, C5 -> step 2,
C6 -> steps 3-4 keep tests untouched, C7 -> step 5, C8 -> step 6); no open design choice. PASS.

# T-0027 plan: one home for the over-budget comparison

Spec: .code-factory/T-0027/spec.md. One commit, no behaviour change.

## Step 1. Add the predicate to `BudgetConfig`
File: `src/code_factory/models.py` (class `BudgetConfig`, ~line 218). Add after the fields:

```python
def is_task_over(self, cost_usd: float) -> bool:
    return self.per_task is not None and cost_usd >= self.per_task


def is_day_over(self, spend_usd: float) -> bool:
    return self.per_day is not None and spend_usd >= self.per_day
```
Check: spec checks 2 and 4.

## Step 2. Table tests for the methods
File: `tests/test_models.py` (exists; add `BudgetConfig` to the `code_factory.models` import).
Add two parametrized tests, names containing `budget_config`:
- `test_budget_config_task_is_over_at_the_limit_not_below_it` — `BudgetConfig(per_task=15.0)`,
  cases `(15.0, True)`, `(15.5, True)`, `(14.999999, False)`; plus `BudgetConfig()` with `1e9` -> False
  (either as a case using a config param or a separate test `test_budget_config_task_is_never_over_without_a_cap`).
- Same shape for `is_day_over` with `per_day=100.0`: `(100.0, True)`, `(100.5, True)`, `(99.99, False)`,
  and `test_budget_config_day_is_never_over_without_a_cap`.
Check: spec check 5 (`uv run pytest -q -k budget_config` -> >= 4 passed).

## Step 3. Lifecycle calls the method
File: `src/code_factory/lifecycle.py`, `_pause_reason` (~line 695). Replace
```python
    per_task = config.budget_usd.per_task
    if per_task is not None and task.cost_usd >= per_task:
```
with
```python
    if config.budget_usd.is_task_over(task.cost_usd):
```
Keep check order: day budget, task budget, backoff. No import change (lifecycle already imports models).
Check: spec checks 1 and 3; `uv run pytest -q tests/test_dispatch.py` passes untouched.

## Step 4. Health delegates
File: `src/code_factory/health.py` (~lines 92-99). Bodies become:
```python
def is_over_task_budget(cost_usd: float, config: FactoryConfig) -> bool:
    return config.budget_usd.is_task_over(cost_usd)


def is_over_day_budget(spend_usd: float, config: FactoryConfig) -> bool:
    return config.budget_usd.is_day_over(spend_usd)
```
Signatures unchanged; `tick.py` and `watchdog_checks.py` untouched.
Check: spec checks 1 and 3; `uv run pytest -q tests/test_health.py tests/test_tick_budget.py` passes;
spec check 6 (those test files and `tests/test_dispatch.py` have no diff vs main).

## Step 5. Close the debt item (same commit)
- `git mv docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md docs/tech_debt/resolved/`
- In the moved file: `Status: active` -> `Status: resolved`; add after `Date:` the line
  `Resolved in: T-0027 commit "refactor(budget): keep the over-budget comparison on BudgetConfig"`
  (repo convention, see resolved/2026-11-09-process-timeout-kills-only-child.md — names the commit by
  subject because the sha does not exist before the commit).
- `docs/tech_debt/INDEX.md`: delete the row under `## Active` (line ~43) and add under `## Resolved`
  (top of list): `- [nice] [The over-budget comparison lives in lifecycle and in health](resolved/2026-11-09-budget-limit-compare-lives-twice.md)`.
Check: spec check 7.

## Step 6. Gate and commit
- `make verify` -> exit 0 (spec check 8).
- One commit, subject `refactor(budget): keep the over-budget comparison on BudgetConfig`, with
  `.code-factory/T-0027/` files included as earlier tasks do.

## Rollback
Pure refactor in one commit: `git revert <sha>` restores both inline comparisons and the active debt item.
No task state or git-automation code touched.
