---
phase: 05-dogfood
plan: 03
subsystem: pipeline
tags: [rename, pinned-pipelines, override, decision-log]
requires:
  - phase: 05-dogfood
    provides: 05-02 acceptance_run stage, L28 open
provides:
  - default pipeline stages run_checks, ai_review, acceptance_run, human_review
  - prompt file ai_review.md
  - pre-rename pinned pipeline fixture and L21 proof test
  - criterion_four_override() helper and its check and e2e tests
  - L28 group "Stage names and the criterion-4 override" (amends L18, L20)
affects: [05-04, 05-05, 05-06]
tech-stack:
  added: []
  patterns: [fixture captured from real pre-change code to prove pin compatibility]
key-files:
  created:
    - tests/fixtures/pinned_pre_rename/pipeline.yaml
    - tests/test_pinned_pre_rename.py
  modified:
    - src/code_factory/default_pipeline.yaml
    - src/code_factory/prompts/ai_review.md
    - tests/test_lifecycle_command.py
    - tests/test_e2e_pipeline.py
    - docs/architecture/decision_log.md
    - docs/architecture/overview.md
    - docs/architecture/workflow.md
    - docs/design/v0.md
    - docs/guides/factory-container.md
key-decisions:
  - "D-11: stages named by who does the work; live files only; pins keep old names (L21)"
  - "D-08: criterion-4 override drops acceptance_run and adds import_contracts; plan gate stays human"
requirements-completed: [DOG-04, DOG-03]
status: complete
completed: 2026-11-11
actuals:
  tokens: 60000
  tasks: 3
  commits: 3
---

# Phase 5 Plan 3: Stage names and the criterion-4 override Summary

`verify_cmd`, `verify_review` and `review` are now `run_checks`, `ai_review` and `human_review` in every live file, tasks pinned under the old names still load and run, and the D-08 override (no `acceptance_run`, plus an `import_contracts` command stage) passes `lifecycle check` and runs a task with fakes.

## Tasks

1. Tracer, rename: `ce840a8`. Pipeline yaml, `git mv` of the verifier prompt, 28 test files, docs, operator guide note, pre-rename fixture and `tests/test_pinned_pre_rename.py` (5 tests).
2. Criterion-4 override: `533c55d`. Helper `criterion_four_override()`, 3 check tests, 1 e2e test; `override_scene` takes `stages`, `templates` and `first_stage`. No source change.
3. L28 group, overview, workflow, v0 section 8: `7d8ea7b`.

## Planner choices (as built)

- The fixture is `dump_yaml(default_pipeline())` captured from the code before any edit (after 05-02, so it already holds `acceptance_run`). The test reads old stage names from the fixture; the test file holds no old id.
- Override command stage is `import_contracts` running `uv run lint-imports`; the e2e test uses `true`. The store `pr_body.md` is the shipped text with the acceptance section cut out at test time, so it cannot drift.
- `criterion_four_override()` also removes `acceptance_report` from `human_review.consumes`, as the plan's truth requires.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Files outside the plan list needed the stage-id rename**
- **Found during:** Task 1
- **Issue:** `tests/test_cli.py`, `test_show_and_tick.py`, `test_tick_errors.py` and `test_watchdog.py` use `"review"` as a stage id with the default pipeline; `tests/test_reports.py` asserts the report class name derived from the stage name.
- **Fix:** renamed the stage id there; `report_model_name("ai_review")` is `AiReviewReport` (the derived name follows the stage, no source change).
- **Commit:** `ce840a8`

**2. [Rule 1 - Bug] Stale stage order in workflow.md**
- **Found during:** Task 3
- **Issue:** the sequence diagram put `rebase` after `ai_review`, contradicting L24 and the v0 table.
- **Fix:** moved the rebase step before `run_checks` while adding the `acceptance_run` step.
- **Commit:** `7d8ea7b`

**3. [Test shape] pinned verifier test asserts the next stage, not its status**
- After the verdict the same tick dispatches `acceptance_run`, so the status is `running`; the test asserts `stage == "acceptance_run"`.

Two pre-commit runs also caught a mypy `no-any-return` in the new helper and a first-commit failure on the report class name; both were fixed before the commit landed (no `--no-verify`).

## Verification

- `make verify`: `1985 passed, 6 deselected in 233.83s (0:03:53)`, exit 0 (ruff, format, mypy strict, import-linter, marker scan clean). The pre-commit hook ran it on all three commits.
- Acceptance greps: old-id grep over src, tests, docs (three exclusions) prints nothing; `lifecycle dump | grep -c "name: human_review"` = 1; `ai_review.md` header is `# Stage: ai_review (task $task)`; `verify_log`/`verdict` artifact names = 2 in the yaml; Task 1 commit touches nothing under `.planning` or `docs/tech_debt/resolved`; Task 2 commit has no `src` change; Task 3 commit removes no line from `decision_log.md`.
- `verify_cmd` and `verify_review` remain only in `docs/architecture/decision_log.md`, `docs/tech_debt/resolved/` and the pre-rename fixture, as the plan allows.

## Unverified

- Live run of the override task (T3, Docker, real `uv run lint-imports`) is plan 05-06; only fakes ran here.
- No pinned task from a running factory container was upgraded; the L21 proof uses a fixture, not a live pin.

## Tracer feedback gate

Self-approved: the tracer's own verify (pinned, architecture, lifecycle command, e2e tests plus `make verify`) passed before expansion work, per the orchestrator instruction.

## Debt and ideas filed

None.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. T-05-03-01..04 are covered by tests (gate assertions on the override, pinned-task run through tick, unknown config key naming, no history rewrite).

## Self-Check: PASSED

Commits `ce840a8`, `533c55d`, `7d8ea7b` exist; `tests/test_pinned_pre_rename.py`, `tests/fixtures/pinned_pre_rename/pipeline.yaml` and `src/code_factory/prompts/ai_review.md` present.
