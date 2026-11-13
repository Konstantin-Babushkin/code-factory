---
phase: quick-261113-ejs
plan: 01
status: complete
commit: 9f3dac0
---

# 261113-ejs: keep the over-budget comparison on BudgetConfig (T-0027)

- `BudgetConfig.is_task_over` / `is_day_over` in models hold the only `>=` budget comparison.
- `lifecycle._pause_reason` calls `config.budget_usd.is_task_over`; `health.is_over_task_budget` /
  `is_over_day_budget` delegate, signatures unchanged (tick, watchdog untouched).
- 8 new `test_budget_config_*` cases in tests/test_models.py; dispatch/health/tick budget tests unchanged.
- Debt item moved to docs/tech_debt/resolved/.
- make verify: 2446 passed, 6 deselected, exit 0. An earlier run hit the known flaky
  `test_kill_group_stops_the_child_and_its_forked_helper` (active debt 2026-11-12-kill-group-test-races-on-proc-read); passed 3/3 alone and on the rerun.
