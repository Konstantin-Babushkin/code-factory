---
phase: 03-full-tick
plan: 07
subsystem: task-store
tags: [report, task-store, atomic-writes, path-containment, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "TaskStore.create_run_dir/run_dir_path/write_run_file, Operations.report, ReportRejected, REPORT_FILE (plan 03-01)"
provides:
  - "task_store constants ARTIFACTS_DIR, FEEDBACK_DIR, QUESTIONS_FILE, ANSWERS_FILE, REVIEW_FILE, STOP_FILE, LAST_TICK_FILE, PROMPT_FILE"
  - "TaskStore: write_artifact, read_artifact, write_feedback, read_feedback, clear_feedback, write_questions, append_answers, write_review, copy_into_run, count_runs, is_stopped, request_stop, clear_stop, write_last_tick_at, read_last_tick_at"
  - "task_store.write_bytes_atomic, append_block, InvalidFileNameError"
  - "operations.MAX_REPORT_BYTES, MAX_COPY_BYTES; Operations.report copies path fields from the worktree into the run dir"
affects: [03-09, 03-10, 03-11]
actuals:
  tokens: 6700
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns:
    - "every runner-written task file has one typed store method; file names come from validated identifiers (^[a-z][a-z0-9_]*$), never agent input"
    - "report = size check -> parse -> validate -> check every path field -> copy -> atomic report.json; all path checks finish before the first copy"
key-files:
  created:
    - tests/test_report_command.py
  modified:
    - src/code_factory/task_store.py
    - src/code_factory/operations.py
    - src/code_factory/tick.py
    - tests/test_task_store.py
    - tests/test_tick_tracer.py
    - tests/fakes.py
key-decisions:
  - "write_text_atomic now delegates to write_bytes_atomic and append_brief_notes shares append_block with append_answers, so there is one atomic-write and one append implementation"
  - "PROMPT_FILE moved from tick.py into task_store.py (the plan's contract); tick imports it"
  - "copy_into_run returns the resolved absolute path and refuses a name with a directory part"
  - "Rejection reason in the warning log is the check message (field name, file name, cap), never file content"
requirements-completed: [REPORT-01, STAGE-01, OPS-11, TICK-01]
coverage:
  - id: D1
    description: "report copies each path field into the run dir as <field>-<sanitized name> and rewrites the field to the absolute store path"
    requirement: REPORT-01
    verification:
      - kind: unit
        ref: "tests/test_report_command.py::test_relative_path_is_copied_into_the_run_dir_and_rewritten"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_absolute_path_inside_the_worktree_is_accepted"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_name_with_spaces_is_stored_with_underscores"
        status: pass
    human_judgment: false
  - id: D2
    description: "report rejects outside-worktree paths (including symlinks), missing files, directories, files over 10 MB, report files over 1 MB, and a task without a worktree; nothing is written"
    requirement: REPORT-01
    verification:
      - kind: unit
        ref: "tests/test_report_command.py::test_path_outside_the_worktree_is_rejected_and_nothing_is_written"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_symlink_pointing_outside_the_worktree_is_rejected"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_file_over_the_copy_cap_is_rejected_and_one_at_the_cap_is_accepted"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_report_file_over_one_megabyte_is_rejected_before_parsing"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_task_without_a_worktree_and_a_path_field_is_rejected"
        status: pass
    human_judgment: false
  - id: D3
    description: "the store owns artifacts, feedback, questions, answers, review, STOP and last_tick_at, each atomically; answers append with fsync; request_stop and clear_stop are idempotent and lock-free; count_runs counts run dirs"
    requirement: TICK-01
    verification:
      - kind: unit
        ref: "tests/test_task_store.py::test_stop_flag_requests_and_clears_idempotently_without_the_tick_lock"
        status: pass
      - kind: unit
        ref: "tests/test_task_store.py::test_append_answers_keeps_every_block_in_order"
        status: pass
      - kind: unit
        ref: "tests/test_task_store.py::test_interrupted_artifact_write_keeps_the_previous_file_and_leaves_no_temp"
        status: pass
      - kind: unit
        ref: "tests/test_task_store.py::test_count_runs_counts_run_dirs"
        status: pass
    human_judgment: false
  - id: D4
    description: "report takes no tick lock, writes only the run dir, and two reports in a row leave the second complete report.json"
    requirement: REPORT-01
    verification:
      - kind: unit
        ref: "tests/test_report_command.py::test_two_reports_in_a_row_leave_the_second_complete_file_and_touch_only_the_run_dir"
        status: pass
      - kind: unit
        ref: "tests/test_report_command.py::test_report_is_accepted_while_the_tick_lock_is_held"
        status: pass
    human_judgment: false
duration: 25min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 07: Report Path Copies and Store Writers Summary

**`report` now copies every `path` field from inside the task worktree into the run dir (sanitized name, size and containment checked, symlinks resolved) and `TaskStore` owns every other file the runner writes outside task.yaml, each atomically.**

## Accomplishments

- Store writers: `artifacts/<name>.json`, `feedback/<stage>.md` (absent reads as empty, clear is idempotent), `questions.md`, `review.md`, `answers.md` (dated heading append with fsync, fsync of the directory on first create), `<tasks_dir>/STOP`, `<tasks_dir>/last_tick_at`, `count_runs`, and `copy_into_run` (byte-exact, atomic, returns the resolved absolute path).
- Report: 1 MB cap checked by `stat` before parsing; path fields resolved against cwd, required to be inside the resolved worktree (`is_relative_to`, so `../` and symlinks out are refused), a regular file, at most 10 MB; destination `<field>-<name with [^A-Za-z0-9._-] replaced by _>`; report re-dumped with the rewritten absolute paths before the atomic `report.json` rename. All path checks run before the first copy, so a rejection leaves the run dir empty.
- Logging: `report rejected` (warning) and `report accepted` (info) carry `task_id`, `stage`, `run_id`, and for rejections `reason` as the check message.

## Task Commits

1. **Task 1: store writers for artifacts, feedback, questions, answers, review, STOP and last tick** - `026c1a0` (feat)
2. **Task 2: report copies path fields from the worktree** - `fb7055a` (feat)

## Verification

`make verify`: 1288 passed, 4 deselected (ruff lint and format, mypy strict, import-linter, marker scan clean). Task 1 tests were run failing (14 failed) before the implementation. Task 2 tests were written after the implementation, so no failing run was observed for them.

## Deviations from Plan

### Process

**1. [Process] RED and GREEN committed together per task**
- **Issue:** the plan asks for `--no-verify` RED commits; this run forbids `--no-verify` and the pre-commit hook runs `make verify`.
- **Fix:** one `feat` commit per task holding tests and implementation (same call as plan 03-05). No standalone `test(03-07)` commit exists. Executed on the main tree, not in a worktree.

### Auto-fixed Issues

**2. [Rule 3 - Blocking] Existing tracer tests used a fake spec path**
- **Found during:** Task 2
- **Issue:** `tests/test_tick_tracer.py` reported `spec_file: /tasks/T-0001/spec.md`, which the new containment rule correctly rejects, and the fake IDE's worktree was `/fake/worktrees/...`, which does not exist.
- **Fix:** added `FAKE_WORKTREES_ROOT` to `tests/fakes.py` (read at call time) and an autouse fixture in the tracer tests pointing it into `tmp_path` with a real `spec.md`. Updated two assertions: the rejection error is no longer the first stderr line (the new `report rejected` JSON log precedes it), and the run dir now gains `spec_file-spec.md` besides `report.json`.
- **Commit:** fb7055a

**3. [Rule 1 - Refactor to avoid duplication] Shared atomic-write and append helpers**
- `write_text_atomic` delegates to the new `write_bytes_atomic` (plan said "a small private `_write_bytes_atomic` next to it"; it is public because tick-side code may need it) and `append_brief_notes` uses the same `append_block` as `append_answers`. Behavior of both unchanged; their tests still pass. `PROMPT_FILE` moved from `tick.py` to `task_store.py`.

## Known Stubs

None.

## Threat Flags

None. T-03-07-01 (path outside worktree, tested with `/etc/hostname`, `../` and a symlink out), T-03-07-02 (sanitized destination name, `copy_into_run` refuses names with a directory part), T-03-07-03 (1 MB and 10 MB caps, tested at the boundary), T-03-07-04 (atomic rename, tested) are mitigated.

## Debt Filed

None.

## Self-Check: PASSED

Files `tests/test_report_command.py`, `src/code_factory/task_store.py`, `src/code_factory/operations.py` and commits `026c1a0`, `fb7055a` verified present.
