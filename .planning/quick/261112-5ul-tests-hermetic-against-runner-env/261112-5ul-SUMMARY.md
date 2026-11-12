---
phase: quick-261112-5ul
plan: 01
subsystem: tests
tags: [tests, hermetic, env]
status: complete
requirements: [T-0006]
key-files:
  modified:
    - tests/conftest.py
actuals:
  tokens: 400
  tasks: 1
  commits: 1
plan_head_before: 06d0b71
plan_head_after: 8df5a4a3748f493d99069202d83895c5c0ed228c
---

# Quick 261112-5ul: Tests hermetic against runner env Summary

An autouse fixture, drop_code_factory_env, in tests/conftest.py now unsets CODE_FACTORY_TASKS_DIR and CODE_FACTORY_CUSTOMIZATIONS_DIR before every test, so make verify gives the same verdict inside and outside the runner.

## Results

- RED (runner vars exported, unchanged tree): `2 failed, 31 passed in 4.48s` (test_init_add_status_json_shows_new_queued_task, test_later_factory_yaml_edits_do_not_change_a_pinned_pipeline).
- GREEN, vars unset: `33 passed in 5.09s`.
- GREEN, runner vars exported: `33 passed in 4.58s`.
- `make verify` with runner vars exported: exit 0, `2244 passed, 6 deselected in 272.93s (0:04:32)`.
- Commit: 8df5a4a, `test: isolate tests from the runner's code-factory env vars`, touches only tests/conftest.py.

The fixture imports the two env-var constants from code_factory.cli rather than repeating the literals. Tests that set a var in their body still do, because the autouse fixture runs first.

## Deviations from Plan

None - plan executed exactly as written.

## Rollback

Revert the single commit.

## Debt and ideas

No debt item or idea was filed.

## Self-Check: PASSED

- tests/conftest.py contains the fixture: FOUND
- commit 8df5a4a is an ancestor of HEAD: FOUND
