---
phase: 01-store-and-lifecycle
plan: 02
subsystem: lifecycle
tags: [lifecycle, dispatch, import-linter, ast, tdd]
requires: [01-01]
provides:
  - pure transition(task, event) over typed events for the full v0 section 6 table plus hold/resume, answer, retry, cancel
  - pure decide_dispatches with WIP cap, stage caps, max_running and feature/priority/created_at order
  - ARCH-01 AST allowlist test and two import-linter contracts
affects: [01-04 operator commands, Phase 3 tick]
status: complete
actuals:
  tokens: 30000
  tasks: 3
  commits: 5
key-files:
  created:
    - src/code_factory/lifecycle.py
    - tests/test_lifecycle.py
    - tests/test_dispatch.py
    - tests/test_architecture.py
  modified:
    - pyproject.toml
    - docs/design/v0.md
key-decisions:
  - "A-1 (operator-approved at plan review): failed + retry -> queued, with a why-comment citing workflow.md; not logged as an Lxx decision, stays a Phase 3 open item"
  - "No now argument on transition(): no M1 rule reads time"
requirements-completed: [LIFE-01, LIFE-02, LIFE-03, LIFE-04, LIFE-05, MODEL-02, ARCH-01, ARCH-02]
---

# Phase 1 Plan 02: Lifecycle and dispatch policy Summary

`lifecycle.py` makes the v0 section 6 transition table and section 7 dispatch rule executable as pure functions that import only `code_factory.models` plus four stdlib modules, locked by an exact AST allowlist and two import-linter contracts.

## Commits

| Commit | Subject |
|--------|---------|
| 7f4d8bd | test(01-02): add failing lifecycle transition table (RED, --no-verify) |
| ca88d45 | feat(01-02): implement pure lifecycle transitions |
| 1596d17 | test(01-02): add failing dispatch decision tests (RED, --no-verify) |
| 49ed97f | feat(01-02): implement pure dispatch decision |
| 279d59c | build(01-02): enforce lifecycle import allowlist and no-network contracts |

## Accomplishments

- 22 frozen slotted event dataclasses, `Event` type alias, `event_kind`, `IllegalTransitionError`; `transition` is one match with `assert_never`, each event handled by a small function that guards on state and raises for any pair outside the table.
- Results always built through `Task.model_validate`, so the D-04 `resume_state` invariant is checked on every transition; `stage_attempts` is always a new dict.
- Attempt semantics: ENTER(stage) sets `attempt=1` and increments `stage_attempts[stage]`; `RunFailed` retries while `attempt < max_attempts`; `VerifyFailed` retries while `stage_attempts[implement] < max_attempts`. The caller never decides retry-or-fail.
- Dispatch: candidates are queued (align) and approved (implement) only; check order wip_cap, stage_cap, max_running; every input task gets exactly one decision.
- Tests: 248 lifecycle case ids containing ` -> ` (one per table row expansion, plus per-state parametrizations and the exhaustive illegal-pair matrix), 28 dispatch tests, 2 architecture tests.
- docs/design/v0.md section 6 hold row now reads "any non-terminal except held/blocked ... held (prior state kept in `resume_state`)".

## Verification

`make verify` in the worktree:
- ruff: `All checks passed!` / `48 files already formatted`
- mypy: `Success: no issues found in 12 source files`
- lint-imports: `Contracts: 3 kept, 0 broken.`
- pytest: `575 passed in 0.69s`
- no `os.system/popen/spawn*/exec*/fork*` calls in src

## Probe results (violations are detected; probes never committed)

Probe line inserted at top of `lifecycle.py`, then removed by edit; `git diff --quiet -- src/code_factory/lifecycle.py` exits 0 afterwards.

- `import code_factory.task_store`: lint-imports `lifecycle imports no code_factory module but models (ARCH-01) BROKEN`, `code_factory.lifecycle -> code_factory.task_store (l.1)`, `Contracts: 2 kept, 1 broken.`; `test_lifecycle_imports_only_allowlisted_modules` FAILED.
- `import json`: lint-imports `Contracts: 3 kept, 0 broken.` (stdlib exactness is the AST test's job); `test_lifecycle_imports_only_allowlisted_modules` FAILED.
- `import subprocess`: lint-imports `phase-1 core makes no subprocess or network calls (ARCH-02) BROKEN`, `code_factory.lifecycle -> subprocess (l.1)`, `Contracts: 2 kept, 1 broken.`; AST test FAILED.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Allowlist violations while writing dispatch**
- **Found during:** Task 2 GREEN (caught before commit by reasoning about the allowlist, not by the test)
- **Issue:** first draft used `collections.Counter` and an `object`-typed sort key; `collections` is not in the allowlist and plan said not to widen it.
- **Fix:** plain `dict[Stage, int]` counters (`dict.fromkeys(Stage, 0)`) and an inline sort-key lambda.
- **Commit:** 49ed97f

**2. [Rule 3 - Blocking] RED test file touched again in the GREEN commit**
- **Issue:** `tests/test_lifecycle.py` needed a `list[TaskState]` annotation for mypy, plus ruff import ordering; `tests/test_dispatch.py` got ruff autofixes. Test behavior unchanged.
- **Commits:** ca88d45, 49ed97f

**3. [Rule 1 - Bug] `_enter` duplicate `run` keyword**
- **Issue:** `Dispatch` passes `run=event.run` through `_enter`, which also set `run=None`; RED correctly failed then GREEN hit a `TypeError` on first run.
- **Fix:** `run` is an explicit `_enter` parameter defaulting to None.
- **Commit:** ca88d45

### Notes

- Test files import `from factories import ...` (matching 01-01's test_models.py), not `tests.factories`.
- Task 3 had no RED step: the architecture test passes against the already-compliant lifecycle.py; the probes serve as the red proof.
- `models.py` untouched. No new dependencies.
- Rebase conflict (row 17) leaves `run` untouched, per the table (only `resume_state` named).

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- src/code_factory/lifecycle.py, tests/test_lifecycle.py, tests/test_dispatch.py, tests/test_architecture.py present
- all five commit hashes above present in `git log main..HEAD`
