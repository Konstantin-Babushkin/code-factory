---
phase: quick-261113-x7l
plan: 01
subsystem: prompts
tags: [prompts, render, tech-debt]
requires: []
provides:
  - discuss and plan prompts name a worktree-relative spec/plan path
affects: [discuss stage, plan stage]
key-files:
  modified:
    - src/code_factory/prompts/discuss.md
    - src/code_factory/prompts/plan.md
    - tests/test_render.py
  renamed:
    - docs/tech_debt/active/2026-11-13-spec-and-plan-file-location-unstated.md -> docs/tech_debt/resolved/
decisions: []
metrics:
  tasks: 2
  completed: 2026-11-14
status: complete
actuals:
  tokens: 1500
  tasks: 2
  commits: 1
plan_head_before: 3935ae206761608eea43bf374034c59fc7aeb6d7
plan_head_after: d97cd7e
---

# Phase quick-261113-x7l Plan 01: Name the worktree path for spec and plan files Summary

The discuss and plan prompts now tell agents to write `.code-factory/$task/spec.md` and `.code-factory/$task/plan.md`, relative to the task worktree root, so `code-factory report` no longer rejects the path as outside the worktree.

## Commit

- d97cd7e: fix(prompts): name the worktree path for spec and plan files

## Tasks

1. Tracer: wrote the 2-case parametrized render test first (seen `2 failed`), then edited both prompts (`2 passed`; all of tests/test_render.py: 50 passed). No line over 90 chars; the old "task directory" wording is gone from both files, including the discuss.md wording that was split over two lines.
2. Moved the debt item to `docs/tech_debt/resolved/`, set `Status: resolved` and a `Resolved in:` line, ran the gate and spec checks, made one commit. No INDEX.md exists (L35).

## Verification

- `make verify`: exit 0, `2600 passed, 6 deselected in 390.99s` (run on the committed tree).
- Spec checks 1-6 and 8 hold: grep counts discuss 0 / plan 0, path greps 1 and 1, T-0042 renders print `True` and `True`, test paths present, resolved count 1 and active count 0.
- `.code-factory/T-0030/` was not staged.

## Deviations from Plan

None. The plan was executed as written.

## Known Stubs

None.

## Deferred Issues

An earlier `make verify` run failed once in `tests/test_process.py::test_kill_group_stops_the_child_and_its_forked_helper`. The `/proc/<pid>/stat` read in `is_alive` raised `ProcessLookupError` when the process vanished between the check and the read. The file is unrelated to this change. It passed 3 of 3 isolated re-runs and the full re-run on the committed tree. I did not file a debt item; this looks like a race in the test helper and is worth one if it recurs.

## Self-Check: PASSED

- FOUND: src/code_factory/prompts/discuss.md, src/code_factory/prompts/plan.md, tests/test_render.py, docs/tech_debt/resolved/2026-11-13-spec-and-plan-file-location-unstated.md
- FOUND: commit d97cd7e
