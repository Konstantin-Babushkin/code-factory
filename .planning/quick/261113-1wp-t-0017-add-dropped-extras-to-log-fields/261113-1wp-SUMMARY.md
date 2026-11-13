---
phase: quick-261113-1wp
plan: 01
subsystem: logging
tags: [logging, allowlist, ast-guard, tech-debt]
status: complete
requirements: [T-0017]
key-files:
  modified:
    - src/code_factory/cli.py
    - tests/test_architecture.py
    - tests/test_tick_tracer.py
    - docs/architecture/decision_log.md
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/resolved/2026-11-10-json-log-formatter-drops-extras.md
decisions:
  - "Option B: extend LOG_FIELDS allowlist (L23, OBS-02); emit-all stays a non-goal"
actuals:
  tasks: 3
  commits: 1
plan_head_before: 97d4755
plan_head_after: fffda29
---

# Quick 261113-1wp: T-0017 dropped extras in JSON logs Summary

`worktree`, `base_ref`, `base_sha`, `operation` and `error` now reach the JSON log line, and an AST guard fails `make verify` when any literal `extra=` key is missing from `LOG_FIELDS`.

## What changed
- `cli.py`: five entries appended to `LOG_FIELDS`; `JsonLogFormatter.format` untouched.
- `tests/test_architecture.py`: `logged_extra_keys` scanner (keyword `extra=`, name `extra` assignment, `*_log_extra` returns; splats skipped), a scanner self-test, and `test_every_logged_extra_key_is_in_log_fields` scanning all of `src/code_factory` including `clients/`.
- `tests/test_tick_tracer.py`: `test_log_formatter_keeps_worktree_and_git_context_keys` (five values kept, `prompt` dropped).
- OBS-02 amendment (one `T-0017` line); debt item moved to `resolved/` and re-linked in INDEX.

## TDD evidence
RED: the guard failed with exactly 5 missing keys and the formatter test failed with KeyError 'worktree' before `cli.py` changed. No extra keys beyond the five were found. GREEN: all new tests pass.

## Verification
- `make verify`: exit 0, `2314 passed, 6 deselected in 252.44s`. The pre-commit hook re-ran it and passed.
- Commit: `fffda29` `fix(logs): emit worktree and git context keys in JSON logs` (single commit).

## Deviations from Plan
None. Plan executed as written.

## Notes
- Main is ahead of this branch and logs two more keys from `clients/t3.py`; not added here per plan. The guard test will report them on rebase.
- The debt file's `Resolved in:` line names the commit subject (a commit cannot hold its own sha).
- Filed no new idea or debt items.

## Self-Check: PASSED
