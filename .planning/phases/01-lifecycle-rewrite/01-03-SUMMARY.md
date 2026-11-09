---
phase: 01-lifecycle-rewrite
plan: 03
subsystem: lifecycle
tags: [pydantic, create_model, string.Template, import-linter, pipeline-validation]

requires:
  - phase: 01-lifecycle-rewrite
    provides: spec models in models.py, pipeline.py loader with check_pipeline and parse_pinned, lifecycle check command
provides:
  - reports.py with StageReport, VerifyLog, RebaseResult, BUILTIN_REPORTS and build_report_model from produces.fields
  - check_pipeline with every L18 load-time rule, all problems collected, each naming the stage
  - code_factory.reports inside the ARCH-01, ARCH-02 and ARCH-03 import contracts
affects: [01-04, 01-05]

actuals:
  tokens: 8800
  tasks: 3
  commits: 7

tech-stack:
  added: []
  patterns:
    - "one-rule functions return PipelineProblem lists; check_pipeline concatenates them in a fixed order"
    - "report models are built only for stages whose field specs passed, so a bad spec never reaches create_model"

key-files:
  created:
    - src/code_factory/reports.py
    - tests/test_reports.py
    - docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md
  modified:
    - src/code_factory/pipeline.py
    - pyproject.toml
    - tests/test_pipeline.py
    - tests/test_lifecycle_command.py
    - docs/tech_debt/INDEX.md

key-decisions:
  - "Enum fields use Literal.__getitem__(tuple(values)); optional fields use Optional.__getitem__ with FieldInfo(default=None); one type: ignore[call-overload] on the create_model call"
  - "gate_field is checked only for stages whose own and consumed producers' field specs passed, so a bad spec yields one problem, not a cascade"
  - "Prompt text rules run only for agent stages that have text; a stage with a prompt name but no text keeps the earlier 'has no text' problem"

requirements-completed: [PIPE-03, PIPE-04, PIPE-05]

duration: 35min
completed: 2026-11-09
status: complete
---

# Phase 1 Plan 03: Typed report models and load-time pipeline rules Summary

**`produces.fields` build typed pydantic report models (seven field types, `outcome` inherited), and `check_pipeline` rejects every L18 mistake at load time, naming the stage and reporting all problems together.**

## L22 operator choice

Read from the 01-01 SUMMARY: option-a, no bundle edits. Modules (report models in reports.py) and Prompt lookup (`$task` placeholder) are unedited, so the plan was built as written.

## Accomplishments

- `reports.py`: `StageReport` (required `outcome`), `VerifyLog` (exit_code, output_tail), `RebaseResult` (base_sha, conflicted_files), `BUILTIN_REPORTS` per non-agent kind, `FIELD_ANNOTATIONS` for str/int/float/bool/list[str]/path, enum as a `Literal`, optional fields with or without default, `report_model_for`, `numeric_field_names` (bool excluded, optional numerics included).
- `check_pipeline` rule groups in a fixed order: stage-local (prompt placement, `run`, `fields`, gate/gate_field pairing, reserved artifact names), field specs (reserved `outcome`, keyword, BaseModel attribute, enum values, defaults by type), cross-stage (duplicate stage and artifact names, `consumes` from earlier stages or `brief`, `on_fail`/`on_reject` targets), prompts (`Template.is_valid`, placeholders limited to consumed names plus `produces_schema`, `feedback`, `task`), report models (`gate_field` declared and numeric).
- `lifecycle check` prints one `code-factory: stage <name>: ...` line per problem; the shipped default pipeline passes every rule; pinned copies are re-checked through `parse_pinned`.
- `code_factory.reports` added to ARCH-01 forbidden modules, ARCH-02 and ARCH-03 source modules; all six contracts kept.

## Task Commits

1. Task 1 RED: `8b572be` test(01-03): add failing auto gate field checks (`--no-verify`, test files only, per red_policy)
2. Task 1 GREEN: `3ca9fac` feat(01-03): check auto gate fields against built report models
3. Task 2 RED: `63c1c06` test(01-03): add failing report schema tests (`--no-verify`, test files only)
4. Task 2 GREEN: `d38dd80` feat(01-03): build typed report models from produces.fields
5. Task 3 RED: `797d4a5` test(01-03): add failing pipeline rule table (`--no-verify`, test files only)
6. Task 3 GREEN: `b77e1c4` feat(01-03): reject pipeline mistakes at load time

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Test row depended on a later task**
- **Found during:** Task 1 GREEN
- **Issue:** the RED row "bool field is not numeric" needs the bool annotation, which the plan adds in Task 2.
- **Fix:** removed the row from Task 1's table and re-added it in Task 3's `test_auto_gate_field_must_be_a_declared_numeric_field` table. It rode with the GREEN commit because RED was already made.
- **Commit:** `3ca9fac`, `b77e1c4`

**2. [Rule 1 - Bug] Two Task 3 test rows built wrong**
- **Found during:** Task 3 GREEN
- **Issue:** the "agent stage without prompt" row replaced `think` with a stage that produced no `idea`, so `ship` also failed on `consumes`; the "all problems together" test ran `resolve_pipeline`, which reads prompt files and stops at the first missing prompt.
- **Fix:** the row now clears only `prompt`; the second assertion goes through `parse_pinned`. Both fixes rode with the Task 3 GREEN commit.
- **Commit:** `b77e1c4`

**3. [Rule 1 - Bug] `get_identifiers()` returns a list**
- **Fix:** wrapped in `set(...)` before the set difference.

Task 1 builds a report model only for stages with an auto gate (the default pipeline has none) because bool, list and path annotations arrive in Task 2; the lazy build is kept in the final design through `report_model_problems`.

## Known Stubs

None.

## Threat Flags

None. T-01-10 (closed `FIELD_ANNOTATIONS`, field names may not be keywords, BaseModel attributes or `outcome`), T-01-11 (placeholders limited to consumed names plus three built-ins, invalid `$` syntax is a load error) and T-01-13 (`on_fail`/`on_reject` targets must exist) are implemented and table-tested. T-01-12 stays transferred to Phase 3.

## Debt filed

`docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md` (nice): `pipeline.py` is now loader plus about 200 lines of pure rule functions; split into `pipeline_rules.py` when the next rule or stage kind lands.

## Verification

`make verify`: exit 0 (ruff and format clean, mypy strict, import-linter 6 kept 0 broken, marker scan clean, pytest 471 passed).

## Self-Check: PASSED

reports.py, tests/test_reports.py and the debt file exist; commits `8b572be`, `3ca9fac`, `63c1c06`, `d38dd80`, `797d4a5`, `b77e1c4` present in `git log`; `VerifyLog.model_fields` sorts to `['exit_code', 'outcome', 'output_tail']`; one `type: ignore[call-overload]` in reports.py.
