---
phase: 01-store-and-lifecycle
plan: 01
subsystem: store
tags: [pydantic, pyyaml, argparse, task-store, tracer]
requires: []
provides:
  - typed models for task.yaml, factory.yaml and journal.jsonl
  - file task store with atomic writes and journal append
  - operations init/add/status and the real code-factory console entry
  - tests/factories.py builders for later plans
affects: [01-02 lifecycle, 01-03 store hardening, 01-04 operator commands]
status: complete
actuals:
  tokens: 7000
  tasks: 2
  commits: 5
tech-stack:
  added: [pydantic 2.14.3, pyyaml 6.0.3, types-PyYAML (dev), pydantic mypy plugin]
  patterns: [frozen extra-forbid pydantic models, cli -> operations -> store -> models layering, atomic temp+fsync+replace writes]
key-files:
  created:
    - src/code_factory/models.py
    - src/code_factory/task_store.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - tests/test_cli.py
    - tests/test_models.py
    - tests/factories.py
  modified:
    - src/code_factory/__init__.py
    - pyproject.toml
    - uv.lock
    - docs/design/v0.md
key-decisions:
  - "D-01, D-02, D-04, D-06, D-07, D-08 implemented as confirmed; v0 sections 5, 9, 10 updated"
  - "RED commits use --no-verify per red_policy Option A; all other commits ran hooks"
requirements-completed: [MODEL-01, MODEL-02, MODEL-03, MODEL-04, STORE-01, OPS-01, OPS-02, OPS-03]
---

# Phase 1 Plan 01: Tracer slice and model validation Summary

`init` -> `add` -> `status --json` works end to end through cli, operations, task_store and frozen pydantic models on the L15 deps, with 13-state, resume_state and config validation locked by table tests.

## Commits

| Commit | Subject |
|--------|---------|
| 716111d | build(deps): add pydantic and pyyaml runtime deps (L15) |
| 1e44215 | test(01-01): add failing end-to-end init/add/status test (RED, --no-verify) |
| 00b5600 | feat(01-01): add init/add/status tracer through cli, operations, store and models |
| bc4f23f | test(01-01): add failing model validation tables (RED, --no-verify) |
| 16e312a | feat(01-01): validate task, config and journal models |

## Accomplishments

- Tracer: real console-script round trip passed (init, add "Add retry cap", status --json gives T-0001 / add-retry-cap / queued / feature, errors empty). Task dir holds task.yaml, brief.md, one-line journal.jsonl.
- Models: constraints on id/slug/priority/attempt/cost, AwareDatetime everywhere, wip_review_cap 5..10, positive stage caps, D-04 resume_state invariant as one after-validator.
- Store: initialize refuses an existing factory.yaml; load_config raises ConfigError for missing/invalid YAML/invalid schema; create_task removes its new dir on any failure; YAML only via safe_load/safe_dump.
- Doc deltas in docs/design/v0.md: title, created_at, resume_state, id/slug rule (section 5); stage_caps (section 9); --tasks-dir and CODE_FACTORY_TASKS_DIR (section 10).

## Verification

- `make verify` final line: `============================== 47 passed in 0.63s ==============================` (ruff, mypy strict, import-linter 1 kept, marker scan all green).
- tests/test_models.py: 45 passed (plan floor 30).
- Acceptance greps: no non-safe yaml loader in src, three packages in uv.lock, doc keys present, tests/test_smoke.py removed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Exception messages vs ruff TRY003**
- **Found during:** Task 1 and Task 2 GREEN
- **Issue:** inline long messages in `raise` failed lint.
- **Fix:** added `InvalidTitleError(InvalidInputError)` (operations.py) and `ResumeStateError(ValueError)` (models.py) that format their own message. Both are subclasses of the planned base types, so the interface names stay exact.
- **Commits:** 00b5600, 16e312a

### Process notes

- **Tracer feedback gate:** workflow is `interactive`, which would pause for a `checkpoint:human-verify` after the tracer. The operator brief directed full execution of 01-01 and return of results, so the tracer `<verify>` (real console-script round trip plus tests) was re-run and passed instead of pausing. Operator reviews the tracer at wave landing.
- **Logging:** no log lines added in this plan. Plan 01-04 owns the logging setup and the "task created" log in operations; adding them here would conflict with that plan.
- RED commit of Task 1 also deleted tests/test_smoke.py (test-only change, as planned).

## Known Stubs

None.

## Threat Flags

None. New surface is local file I/O inside the operator-chosen tasks dir; covered by T-01-01..T-01-05.

## Issues Encountered

- `LoadedTasks.errors` is always empty and a malformed task.yaml raises raw (planned; per-task error capture lands in 01-03).

## Self-Check: PASSED

Files and commits 716111d, 1e44215, 00b5600, bc4f23f, 16e312a verified present.
