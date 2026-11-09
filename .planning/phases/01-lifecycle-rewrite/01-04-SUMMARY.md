---
phase: 01-lifecycle-rewrite
plan: 04
subsystem: lifecycle
tags: [state-machine, pure-interpreter, stage-outcome-routing, config-validation]

requires:
  - phase: 01-lifecycle-rewrite
    provides: Position/transition skeleton and operator events (01-02), pipeline rules and typed reports (01-03)
provides:
  - StageDone(outcome) fixed routing for any valid pipeline (ok, fail, needs_human, questions, auto gate)
  - Dispatch, RunFailed, BudgetExceeded, Answer, Retry events; Event union of 11
  - L22 failure counter in stage_attempts (failed runs only), cap ends at failed, retry restores the budget
  - unknown_config_stage_keys: load error in resolve_pipeline, warning in plan_tick
affects: [01-05, phase-3-tick]

actuals:
  tokens: 8600
  tasks: 3
  commits: 6

tech-stack:
  added: []
  patterns:
    - "one match per event and one match per outcome, both closed with assert_never"
    - "decide (_count_failure) separate from act (handlers compare with max_attempts and build the result)"
    - "routing reads stage names, gate and on_fail from the Pipeline argument; no default-pipeline stage id literal in lifecycle.py"

key-files:
  created: []
  modified:
    - src/code_factory/lifecycle.py
    - src/code_factory/pipeline.py
    - src/code_factory/operations.py
    - tests/test_lifecycle.py
    - tests/test_pipeline.py
    - tests/test_lifecycle_command.py
    - tests/test_show_and_tick.py

key-decisions:
  - "StageDone shape (outcome, max_attempts, max_ambiguity, gate_value, error) accepted by the operator at the tracer checkpoint, unchanged"
  - "Unknown config stage key is a load error at resolve_pipeline but only a warning at tick time (a typo must not stall every task)"

patterns-established:
  - "Case table rows carry their own pipeline so generic-pipeline rows share the named-row harness"

requirements-completed: [PIPE-02, PIPE-01]

duration: 45min
completed: 2026-11-09
status: complete
---

# Phase 1 Plan 04: Pure interpreter outcome routing and config stage keys Summary

**One `StageDone(outcome)` event routes any valid pipeline by the fixed L21 rule with an L22 failed-run counter, plus RunFailed/BudgetExceeded/Answer/Retry, and config `stage_caps`/`stage_timeout_minutes` keys must name real stages.**

## L22 operator choice

Read from the 01-01 SUMMARY: option-a, no bundle edits. Nothing this plan builds on was edited, so it ran as written.

## Accomplishments

- Tracer: the default pipeline walks `discuss:queued` to `done` with Dispatch, StageDone(ok) and Approve only; `stage_attempts` stays `{}` (dispatch does not count). The StageDone shape was approved at the checkpoint.
- Outcome routing: ok follows the stage gate (none advances, human waits, auto advances only with a numeric value `<= max_ambiguity`, else waits); fail adds 1 to the failing stage's count, ends at `(stage, failed)` once the new count `>= max_attempts`, else goes to `on_fail` or the same stage; needs_human and questions go to blocked with `resume_status=queued`.
- RunFailed shares the same failure count (relaunch in place below the cap, failed at it); BudgetExceeded fails without touching the count; Answer returns a blocked task to its prior status; Retry from failed goes to the first stage with `attempt=0`, `stage_attempts={}`, `last_error=None`.
- Named tests: `test_rejects_do_not_consume_the_failure_budget`, `test_failure_cap_ends_at_failed_and_retry_restores_the_budget`, a 2-stage (command, publish_pr human) walk, a gate-free 3-stage walk, and the full legal/illegal matrix over 11 event kinds and 8 statuses (279 lifecycle tests).
- D-04: `unknown_config_stage_keys` is pure; `resolve_pipeline` raises `PipelineError` (`lifecycle check` exits 1 naming `stage_caps` and `deploy`); `plan_tick` logs `config stage key unknown` once per problem, only when a task loaded, dispatch decisions unchanged.

## Task Commits

1. Task 1 RED: `2fbde22` test(01-04): add failing default pipeline walk (`--no-verify`, tests only, per red_policy)
2. Task 1 GREEN: `f5cd221` feat(01-04): route stage_done ok through the pinned pipeline
3. Task 2 RED: `b4531a9` test(01-04): add failing outcome routing table (`--no-verify`, tests only)
4. Task 2 GREEN: `19b6944` feat(01-04): route every stage outcome by the fixed pipeline rule
5. Task 3 RED: `f7a65ef` test(01-04): add failing config stage key checks (`--no-verify`, tests only)
6. Task 3 GREEN: `a74b95c` feat(01-04): check config stage keys against the resolved and pinned pipelines

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Over-long test id string (E501)**
- **Found during:** Task 2 GREEN (`make verify`)
- **Issue:** the auto-gate row id in the RED test file exceeded the 100-column lint limit.
- **Fix:** shortened the id wording; the edit rode with the Task 2 GREEN commit.
- **Commit:** `19b6944`

None other. The plan was executed as written.

## Known Stubs

None.

## Threat Flags

None. T-01-14 (every fail/run_failed bumps the failing stage's count; only retry resets it; reject, hold, resume, answer, approve leave it alone), T-01-15 (auto gate needs a numeric value within `max_ambiguity`) and T-01-16 (illegal pairs raise, results revalidated through `Task.model_validate`) are implemented and table-tested.

## Notes

`_stage_done_fail` and `_run_failed` each build the same "failed at the cap" result; small duplication, left as is (two call sites, no third in sight). `pipeline.py` grew by one pure rule function, consistent with the existing debt item on splitting loader and rules. No new debt filed.

## Verification

`make verify`: exit 0 (ruff, format, mypy strict, import-linter, marker scan clean; pytest 620 passed).

## Self-Check: PASSED

Commits `2fbde22`, `f5cd221`, `b4531a9`, `19b6944`, `f7a65ef`, `a74b95c` present in `git log`; 11 event classes, 3 `assert_never`, 1 `_count_failure` in lifecycle.py; `unknown_config_stage_keys` used in operations.py and pipeline.py.
