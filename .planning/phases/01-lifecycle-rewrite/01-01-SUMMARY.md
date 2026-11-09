---
phase: 01-lifecycle-rewrite
plan: 01
subsystem: lifecycle
tags: [pydantic, yaml, importlib.resources, import-linter, cli]

requires:
  - phase: baseline-m1
    provides: task store, config loading, CLI shell
provides:
  - L22 decision-log entry (Phase 1 representation choices)
  - leaf module status.py (Status enum, PARKED_STATUSES, FINISHED_STATUSES)
  - pipeline spec models in models.py and FactoryConfig.lifecycle
  - pipeline.py loader (default or full override, prompt lookup, pinned-copy parser)
  - shipped default_pipeline.yaml and four stage prompts
  - code-factory lifecycle dump and lifecycle check
  - REQUIREMENTS.md re-mapped to PIPE-01..PIPE-06
affects: [01-02, 01-03, 01-04, 01-05]

actuals:
  tokens: 13500
  tasks: 3
  commits: 4

tech-stack:
  added: []
  patterns:
    - "shipped yaml and prompts read through importlib.resources.files"
    - "leaf module guarded by an AST import allowlist"

key-files:
  created:
    - src/code_factory/status.py
    - src/code_factory/pipeline.py
    - src/code_factory/default_pipeline.yaml
    - src/code_factory/prompts/discuss.md
    - src/code_factory/prompts/plan.md
    - src/code_factory/prompts/implement.md
    - src/code_factory/prompts/verify_review.md
    - tests/test_lifecycle_command.py
    - tests/test_pipeline.py
  modified:
    - docs/architecture/decision_log.md
    - src/code_factory/models.py
    - src/code_factory/task_store.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/test_architecture.py
    - tests/test_models.py
    - .planning/REQUIREMENTS.md
    - .planning/ROADMAP.md

key-decisions:
  - "L22 logged: Status vocabulary in leaf status.py, attempt counter counts failed runs"
  - "pipeline.py owns stage labelling for validation errors; task_store reuses stage_label"

requirements-completed: [PIPE-05]  # PIPE-03 only partly (unknown kind); plan 01-03 completes it

duration: 25min
completed: 2026-11-09
status: complete
---

# Phase 1 Plan 01: Pipeline loader and lifecycle dump|check Summary

**YAML stage pipeline loader with shipped default, full-replace override, and `lifecycle dump|check` naming the offending stage; leaf `status.py` added and ARCH-01 widened by that one module.**

## L22 operator choice

Option: option-a
Bundle edits: none

The operator answered Task 1 in-session (2026-11-09: "option-a, no bundle edits"). No file was written for Task 1. L22 was appended to the decision log verbatim. Later plans that build on a bundle item (Status vocabulary, Stage on a task, Pinned pipeline, Modules, Prompt lookup, Caps and timeouts, Retry bound on `on_fail`, Attempt counter counts failed runs, WIP cap (L05) from the pipeline, Operator and PR events) find no edited item.

## Accomplishments

- `lifecycle dump` prints the shipped default without a task store; `lifecycle check` reports `pipeline ok (default|override): <stage names>`, exit 1 with the stage named on unknown kind or missing prompt.
- Spec models (`StageSpec`, `Pipeline`, `PipelineFile`, `FieldSpec`, `ProducesSpec`, enums) and `FactoryConfig.lifecycle` are shape-only; semantic rules stay in pipeline.py for plan 01-03.
- Prompt lookup reads `<tasks_dir>/templates/<name>` first, then the shipped package prompt.
- `status.py` imports only `enum`; ARCH-01 widened visibly (pyproject contract name, `LIFECYCLE_IMPORT_ALLOWLIST`, `test_status_module_imports_only_enum`).
- `ConfigError` text for a bad override reads `invalid config: stage ship: kind: Input should be ...`.
- REQUIREMENTS.md: PIPE-01..06 added, 27 old Phase 1 IDs marked Baseline (12 kept, 15 superseded); one L22 note under ROADMAP Phase 1 criterion 6.

## Task Commits

1. Task 1 (L22 checkpoint): satisfied by the operator answer, no commit
2. Task 2 step 0: `545c0a8` docs(decisions): log L22 phase 1 representation choices
3. Task 2 RED: `0860f38` test(01-01): add failing lifecycle dump and check tests (`--no-verify`, test files only, per red_policy)
4. Task 2 GREEN: `8365fc0` feat(01-01): load and check the yaml stage pipeline
5. Task 3: `39d1b8b` docs(requirements): re-map phase 1 to the yaml pipeline scope

## Deviations from Plan

None. The plan executed as written. Notes on judgment calls inside the plan's latitude:

- `stage_label` and `problems_from_validation` are public in pipeline.py so `task_store.config_problems` reuses the same stage labelling instead of duplicating it.
- `build_pipeline` is an internal helper shared by `resolve_pipeline` and `default_pipeline`.

## Shipped prompts name a command Phase 3 adds

The four prompts in `src/code_factory/prompts/` end with `code-factory report $task <stage> --file <path to the JSON file>`. The `report` command arrives in Phase 3; no stage executor renders these prompts before then.

## Known Stubs

None.

## Threat Flags

None. T-01-01 (safe_load, extra=forbid), T-01-02 (bare `*.md` `PromptName`) and T-01-03 (logs carry only override/default and a count) are implemented as planned.

## Verification

`make verify`: exit 0 (ruff, format, mypy strict 23 source files, import-linter 6 kept 0 broken, marker scan, pytest 700 passed).

## Self-Check: PASSED

Created files exist (status.py, pipeline.py, default_pipeline.yaml, four prompts, two new test files); commits `545c0a8`, `0860f38`, `8365fc0`, `39d1b8b` present in `git log`.
