# Invalid-UTF-8 task.yaml or factory.yaml crashes the store

Severity: must
Effort: low
Status: resolved
Resolved in: fix(store): report invalid UTF-8 in task, config and prompt files
Date: 2026-11-09
Source: phase 1 code review WR-01 (`.planning/phases/01-lifecycle-rewrite/01-REVIEW.md`), reproduced by the phase verifier
Related files:
- src/code_factory/task_store.py:131 (`read_task` catches OSError, YAMLError, ValidationError only)
- src/code_factory/task_store.py:259 (`load_config`)
- src/code_factory/pipeline.py:81 (template read)

## Context
`UnicodeDecodeError` is a `ValueError`, so it escapes `read_task`. `status` and `tick` die with a traceback because of one corrupt task. L22 promises per-task load errors. `pipeline.yaml` is already handled and tested; `task.yaml`, `factory.yaml` and prompt templates are not.

Seen again 2026-11-10: 03-REVIEW WR-04: `load_tasks` catches only `TaskUnreadableError`, so the `UnicodeDecodeError` from `read_task` still takes down `tick`, `status` and `plan_tick`; the Phase 3 verifier confirmed it.

## Why it matters
One corrupt file stops the whole conveyor instead of parking one task.

## Next step
Catch `UnicodeDecodeError` in `read_task` (raise `TaskUnreadableError`), `load_config` (`ConfigError`) and the template read. Add a `task.yaml` test with `b"\xff\xfe\x00"`. Fix before Phase 3 `tick` runs unattended.
