---
phase: 05-dogfood
plan: 02
subsystem: pipeline
tags: [acceptance-run, side-session, report-contract, pr-body]
requires:
  - phase: 05-dogfood
    provides: 05-01 pinned runner, L28 opened
provides:
  - acceptance_run stage (kind agent, acceptance true) between verify_review and review
  - AcceptanceReport with the all_passed rule (mirror of VerifierReport)
  - shared side-session path for the verifier and acceptance stages
  - PR body section "Acceptance run" carrying the case lines
  - L28 "Acceptance run" group, v0 section 8 row and rule
affects: [05-03, 05-04, 05-05, 05-06]
tech-stack:
  added: []
  patterns: [role flag on StageSpec selects session and report base]
key-files:
  created:
    - src/code_factory/prompts/acceptance_run.md
    - tests/test_stage_acceptance.py
    - docs/tech_debt/active/2026-11-11-pr-body-has-no-length-cap.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/reports.py
    - src/code_factory/pipeline.py
    - src/code_factory/stages/agent.py
    - src/code_factory/stages/agent_run.py
    - src/code_factory/stages/branches.py
    - src/code_factory/default_pipeline.yaml
    - src/code_factory/prompts/discuss.md
    - src/code_factory/prompts/verify_review.md
    - src/code_factory/prompts/pr_body.md
    - docs/design/v0.md
    - docs/architecture/decision_log.md
    - docs/tech_debt/INDEX.md
key-decisions:
  - "D-10 session placement: option-a, own worktree branched from the task branch HEAD (operator reply: \"a\")"
  - "D-09a as a prompt rule, not a structured schema"
  - "Role flag acceptance: true, not a generic pass_field"
requirements-completed: [DOG-04, DOG-03]
status: complete
completed: 2026-11-11
actuals:
  tokens: 60000
  tasks: 3
  commits: 2
---

# Phase 5 Plan 2: Acceptance run Summary

The default pipeline now runs `acceptance_run` in a fresh T3 thread on the implementer model, in its own worktree branched from the task branch; it fails back to `implement` unless `all_passed` is true, and the draft PR body carries its case lines.

## Task 1 decision (D-10)

Checkpoint decision answered by the operator before execution. Operator reply, verbatim: "a" (option-a: own worktree branched from the task branch HEAD). Recorded in L28. The operator also asked for no intermediate human gates unless a critical issue.

## Tasks

1. D-10 decision: recorded, no commit.
2. Tracer and full acceptance stage: `099fae8`.
3. v0 section 8, L28 group, PR body length debt: `197428f`.

## Planner choices

- D-09a is a prompt rule: `acceptance_checks` stays `list[str]` written as `<steps> -> expected: <result>`. Rejected: a list-of-object field type. Accepted risk: a still-unreproducible check fails `acceptance_run` and goes back to `implement`, which cannot fix the spec.
- Role flag `acceptance: true` mirrors `verifier: true`. Rejected: a generic `pass_field`.
- `acceptance_run` consumes only `spec` and `implementation`.
- Side-session thread title is now `{session branch} {stage name} {task id}`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Existing tests assumed seven stages and a review right after verify_review**
- **Found during:** Task 2 (`make verify`)
- **Issue:** inserting the stage broke tests outside the plan's file list: `tests/test_render.py`, `tests/test_lifecycle.py`, `tests/test_observability.py`, `tests/tick_harness.py` (shared `REVIEW_ARTIFACTS` lacked `acceptance_report`, so the publish stage could not render `$acceptance_report`; 18 failures in total across the tick, render, lifecycle and observability suites).
- **Fix:** added `ACCEPTANCE_REPORT` to the harness and `REVIEW_ARTIFACTS`, the new walk and counts (8 stages, 5 agent dispatches, 8 run ends) in lifecycle and observability tests, `acceptance_report` in `body_inputs`.
- **Commit:** `099fae8`

**2. [Rule 1 - Bug in test expectation] Case line in the PR body is YAML-wrapped**
- **Found during:** Task 2 tracer
- **Issue:** artifacts are rendered as YAML at width 80, so a long case line is folded across lines in the PR body.
- **Fix:** the e2e test compares the case line with whitespace normalized. Behavior unchanged; the folded text is still the full case line.

**3. [Test update] `test_end_to_end_with_fakes_the_second_thread_gives_the_verdict`**
- After the verdict the task now moves to `acceptance_run` and starts a third thread, so the test asserts that instead of `review`.

### Fail-back detail

The fail-back e2e test asserts the task is queued at `implement` and the feedback file carries the failing case line; the task waits out the retry backoff before the next dispatch, as for any `on_fail`.

## Verification

- `make verify`: `1976 passed, 6 deselected in 190.95s (0:03:10)`, exit 0 (ruff, format, mypy strict, import-linter, marker scan clean). The pre-commit hook ran it on both commits.
- Acceptance greps: `acceptance: true` 1 line; `acceptance_report` 2 lines in the pipeline yaml; `verify_log`/`verdict` artifact names unchanged (2); `lifecycle dump` lists `acceptance_run` once; `acceptance_run` appears 3 times in v0.
- Tests added: `tests/test_stage_acceptance.py` (15), plus acceptance cases in reports, report command, pipeline loader (command stage, both flags, missing/wrong `all_passed`), architecture, lifecycle command, e2e (tracer and fail-back).

## Tracer feedback gate

Self-approved: the tracer's own verify (e2e through `acceptance_run` with fakes) passed before expansion work, per the orchestrator instruction.

## Unverified (needs live T3, plan 05-06)

- A real `t3 thread start` for the acceptance session on the implementer model, and that the thread can run commands and write files in its worktree (plan ASSUMPTION: same runtime permissions as the implementer thread). Only fakes ran.
- That an agent follows the `cases` line format and the 5-line clipping in `acceptance_run.md`; no live agent was run.
- Per-project setup cost in the session worktree (`uv sync`) is not measured.

## Debt filed

`docs/tech_debt/active/2026-11-11-pr-body-has-no-length-cap.md` (must, low), INDEX row added in the same commit as the L28 change.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. T-05-02-01..04 and 06 are covered by tests (own session branch, task thread receives no acceptance message, `ok` without `all_passed` rejected, session released on finish, error and cancel, branch guard).

## Self-Check: PASSED

Commits `099fae8` and `197428f` exist; created files present (`acceptance_run.md`, `tests/test_stage_acceptance.py`, the debt item).
