---
phase: 03-full-tick
plan: 08
subsystem: pipeline
tags: [prompts, pr-body, report-schema, pipeline-loader]
requires:
  - phase: 03-full-tick
    provides: "03-01 render.py and PromptInputs, 03-03 report_command and StageReport.questions"
provides:
  - "Numeric minimum/maximum on produces.fields, enforced by the built report model"
  - "Runner-appended report contract on every agent stage message"
  - "artifact_block yaml rendering of consumed artifacts"
  - "Pinned, load-validated pr_body.md per publish_pr stage plus render_pr_body"
  - "D-10 default order with rebase before verification"
affects: [03-09, 03-10, 03-14]
tech-stack:
  added: []
  patterns:
    - "Report-reserved field names derived from StageReport.model_fields"
    - "One template-name/placeholder table per stage kind (template_name_of, placeholders_of)"
key-files:
  created:
    - src/code_factory/prompts/pr_body.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/reports.py
    - src/code_factory/pipeline.py
    - src/code_factory/render.py
    - src/code_factory/default_pipeline.yaml
    - src/code_factory/prompts/discuss.md
    - src/code_factory/prompts/plan.md
    - src/code_factory/prompts/implement.md
    - src/code_factory/prompts/verify_review.md
    - tests/test_render.py
    - tests/test_pipeline.py
    - tests/test_reports.py
    - tests/test_models.py
    - tests/test_lifecycle.py
    - tests/test_lifecycle_command.py
    - tests/test_cli.py
    - tests/test_operator_commands.py
    - tests/test_task_store.py
key-decisions:
  - "REPORT_RESERVED_FIELDS is frozenset(StageReport.model_fields) in reports.py, shared by the loader and artifact_block"
  - "A publish_pr stage that consumes fewer artifacts than the shipped pr_body.md names needs its own templates/pr_body.md (load error otherwise)"
requirements-completed: [REPORT-02, PROMPT-01, STAGE-01, STAGE-02, STAGE-04]
duration: 40min
completed: 2026-11-09
status: complete
actuals:
  tokens: 30000
  tasks: 3
  commits: 3
---

# Phase 3 Plan 08: Prompts, PR body and report schemas Summary

Report contract appended by the runner, yaml artifact blocks, a pinned and validated PR body template, numeric bounds (ambiguity 0-1) and the D-10 order with rebase before verification.

## What was built

- Task 1: `FieldSpec.minimum/maximum` become `ge/le` on the built report model. Loader rules: bounds only on int/float, `minimum <= maximum`, default inside bounds, `questions` reserved, first stage must be `kind: agent`. Default spec `ambiguity` is `{type: float, minimum: 0, maximum: 1}`.
- Task 2: `artifact_block` (declared key order, literal blocks for multi-line text, unicode kept, `outcome`/`questions` dropped), `report_contract`, and `render_stage_message` now appends the single `When done, run:` block. The four shipped prompts lost their own report line; implement tells the agent to run `/gsd-quick --validate`.
- Task 3: `pr_body.md` shipped template, pinned into `prompts[<publish stage>]` by `build_pipeline`, overridable in `<tasks_dir>/templates/`, validated against `consumes | {task, cost, attempts}`. `PrBodyInputs` and `render_pr_body` added. Default order is discuss, plan, implement, rebase, verify_cmd, verify_review, review; review consumes spec, implementation, verify_log, verdict.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] One commit per task instead of RED/GREEN pairs**
- **Issue:** the plan's RED policy uses `--no-verify`; the executor contract forbids it and pre-commit runs `make verify`.
- **Fix:** tests and implementation land in one commit per task (same approach as 03-05).
- **Commits:** 4207699, 826a47b, 221f3b8

**2. [Rule 1 - Lint] `prompt_messages(text, allowed)` drops the unused `stage` argument**
- **Issue:** the interface block listed `prompt_messages(stage, text, allowed)`; `stage` would be unused and ruff ARG001 rejects it.
- **Fix:** signature is `prompt_messages(text, allowed)`; callers pass `placeholders_of(stage)`.

**3. [Rule 3 - Blocking] Existing tests with command-first or body-less custom pipelines updated**
- First-stage rule and pinned PR body forced test pipelines in test_cli, test_lifecycle_command, test_operator_commands, test_task_store and test_pipeline to start with an agent stage and to carry a `pr_body.md` text (as the plan anticipated). `task_dirs` in test_cli now counts only `T-*` directories because the helper creates `templates/`.

**Total deviations:** 3, none changing behavior outside the plan.

## Known Stubs

None.

## Threat Flags

None. Mitigations T-03-08-01..04 are covered by load-time placeholder validation, the proof-section-only-verify_log template, path fields rendered as paths, and 0-1 bounds at report time.

## Notes for later plans

- tick.py `_message` still passes only `brief` as an artifact; 03-09 must build artifact blocks with `artifact_block` for the other consumed artifacts and write `prompt.md` atomically.
- Nothing calls `render_pr_body` yet; the publish executor wiring (cost computed from tokens x price, `runs`) belongs to a later plan.

## Verification

`make verify`: 1348 passed, 4 deselected (ruff, mypy, import-linter, marker scan clean).

No tech debt or idea items filed.

## Self-Check: PASSED

- src/code_factory/prompts/pr_body.md present
- commits 4207699, 826a47b, 221f3b8 present
