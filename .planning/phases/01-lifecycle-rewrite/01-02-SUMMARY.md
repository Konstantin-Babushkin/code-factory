---
phase: 01-lifecycle-rewrite
plan: 02
subsystem: lifecycle
tags: [pydantic, yaml, pure-functions, pinned-pipeline, cli]

requires:
  - phase: 01-lifecycle-rewrite
    provides: status.py leaf (Status, PARKED/FINISHED sets), pipeline.py loader (resolve_pipeline, default_pipeline, parse_pinned)
provides:
  - Task(stage, status, resume_status) typed by Status; Gate, Stage, TaskState removed
  - per-task pinned pipeline.yaml written by add, re-validated on every read
  - operator half of the pure lifecycle (approve, reject, hold, resume, cancel) resolved against the task's pipeline
  - decide_dispatches over per-task pipelines with the WIP cap derived from the pipeline
  - stage:status CLI output and status --json stage, status, resume_status, waiting_gate_kind
affects: [01-03, 01-04, 01-05]

actuals:
  tokens: 33800
  tasks: 1
  commits: 3

tech-stack:
  added: []
  patterns:
    - "stage names reach lifecycle only through the Pipeline argument"
    - "old-shape or inconsistent task dirs surface as per-task load errors, never guessed"

key-files:
  created: []
  modified:
    - src/code_factory/models.py
    - src/code_factory/lifecycle.py
    - src/code_factory/task_store.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - tests/factories.py
    - tests/test_lifecycle.py
    - tests/test_dispatch.py
    - tests/test_models.py
    - tests/test_task_store.py
    - tests/test_operator_commands.py
    - tests/test_show_and_tick.py
    - tests/test_cli.py

key-decisions:
  - "reject and approve never touch stage_attempts or attempt (L22: only failed runs count)"
  - "StageNotInPipelineError (ValueError) for a transition on a stage the pipeline lacks; the store already refuses such tasks on load, so it signals a caller bug"
  - "WIP-capped stage is the stage after the last gated stage before the first publish_pr stage, or the first stage when none is gated"

requirements-completed: [PIPE-01, PIPE-02, PIPE-06]

duration: 40min
completed: 2026-11-09
status: complete
---

# Phase 1 Plan 02: (stage, status) on the pinned pipeline Summary

**Task state is now `(stage, status)` from the fixed L21 status set; `add` pins the resolved pipeline to `pipeline.yaml`, and operator commands, dispatch, WIP cap and CLI output all read that pinned copy.**

## Performance

- **Duration:** about 40 min
- **Tasks:** 1 (tracer, RED + GREEN)
- **Files modified:** 13

## Accomplishments

- `TaskState`, `Stage`, `Gate`, `INVALID_RESUME_TARGETS`, `default_stage_timeouts`, `gate_default` and `debt_feeder.gate` are gone; `models.py` names no status member (it reads only `PARKED_STATUSES` / `FINISHED_STATUSES`).
- `Task` gained `check_resume_status` and `check_stage_presence` (finished tasks have no stage, all others have one); `JournalEntry` records from/to stage and status.
- `lifecycle.transition(task, event, pipeline)`: approve (next stage queued, or done on the last stage), reject (stage `on_reject`, itself, or first stage for `--respec`; `stage_attempts` untouched), hold/resume (status kept and restored), cancel from every non-finished status.
- `task_store` writes `pipeline.yaml` inside the existing rollback block, never rewrites it in `save_transition`, and reports per-task load errors for a missing or invalid pipeline, an old `state:` task.yaml, or a stage (or `stage_attempts` key) not in the pinned pipeline.
- `decide_dispatches(tasks, pipelines, config)` counts review-gate waits from each task's own pipeline and caps only the stage after the last gate before `publish_pr`.
- Spot check: `init`, `add "A"`, `status --json` on a fresh store shows stage `discuss`, status `queued`.

## Task Commits

1. RED: `cda9fdf` test(01-02): rewrite tests for (stage, status) on the pinned pipeline (`--no-verify`, test files only, per red_policy)
2. GREEN: `944aa7b` feat(01-02): switch task state to (stage, status) on the pinned pipeline
3. Follow-up: `0ae794a` test(01-02): cover a non-UTF-8 pipeline.yaml as a load error

GREEN commit sha for plan 01-05 to cite when resolving the docs tech debt: `944aa7b`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Test row built with wrong expectation**
- **Found during:** GREEN verification
- **Issue:** `test_wip_cap_reads_each_tasks_own_pinned_pipeline` (my RED test) put a gate on stage `a`, which makes stage `b` the capped stage, so the "pinned" task at `b` was correctly capped. The row did not distinguish the two pipelines.
- **Fix:** the custom pipeline now gates a stage named `implement`, so its capped stage is `b` while the default pipeline caps `implement`; the same stage name now gets different decisions per pinned pipeline.
- **Files modified:** tests/test_dispatch.py
- **Commit:** `944aa7b` (test fix rode with the GREEN commit because the RED commit was already made)

**2. [Rule 2 - Missing critical] Invalid UTF-8 in pipeline.yaml**
- `read_pinned_pipeline` also maps `UnicodeDecodeError` to a per-task load error, so one corrupt file cannot crash `load_tasks`. Covered by `0ae794a`.

**3. [Lint] `StageNotInPipelineError`**
- ruff TRY003 rejected inline `ValueError` messages; a small `ValueError` subclass carries the message instead.

## Known Stubs

None.

## Threat Flags

None. T-01-05 (pinned pipeline re-validated on every load, unknown stages rejected), T-01-06 (Task validators, old shape fails to load), T-01-07 (one journal line per transition with from/to stage and status) and T-01-08 (logs carry ids, stage, status, reason, attempt only) are implemented and tested.

## Debt filed

None filed. Note for later: `show` reads the task with the lenient `load_task` rather than `load_pinned`, so it still prints a task whose pipeline.yaml is broken (status and tick report the load error).

## Verification

`make verify`: exit 0 (ruff and format clean, mypy strict 23 source files, import-linter 6 kept 0 broken, marker scan clean, pytest 378 passed). Test count dropped from 700 because the 13-state illegal-pair matrix collapsed to the 8-status by 5-event matrix.

## Self-Check: PASSED

Modified files exist; commits `cda9fdf`, `944aa7b` and `0ae794a` present in `git log`; acceptance greps (no `TaskState|Gate|Stage.|gate_default|resume_state` in src, one `from code_factory.status import` each in models.py and lifecycle.py, no `Status.X` access in models.py) hold.
