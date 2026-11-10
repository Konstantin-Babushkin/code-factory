---
phase: 03-full-tick
plan: 19
subsystem: git-safety
tags: [branch-guard, worktree-guard, wr-05, gap-closure]
requires:
  - phase: 03-full-tick
    provides: "SourceControlError classified as a permanent run error (03-16), per-provider usage (03-18)"
provides:
  - "stages/branches.py: task_branch (moved from agent.py), ForeignBranchError, checked_task_branch, checked_verifier_branch"
  - "publish, merge cleanup and verifier release check the branch before any push, branch -D, push --delete or worktree remove"
  - "GitClient.clean_up binds the worktree to the guarded branch via git worktree list --porcelain -z; GitClient.push requires the worktree HEAD on the pushed branch"
affects: [03-20]
actuals:
  tokens: 5100
  tasks: 3
  commits: 2
key-files:
  created:
    - src/code_factory/stages/branches.py
    - tests/test_stage_branches.py
  modified:
    - src/code_factory/stages/agent.py
    - src/code_factory/stages/publish_pr.py
    - src/code_factory/tick.py
    - src/code_factory/clients/git.py
    - tests/test_stage_publish.py
    - tests/test_stage_verifier.py
    - tests/test_tick_gates.py
    - tests/test_git_client.py
key-decisions:
  - "Task 1 (checkpoint:decision), operator answer: option-c (recommended). Worktree is bound to the guarded branch inside the git client; no config key, no Collaborators change."
  - "ForeignBranchError subclasses SourceControlError so every call site already handles it the safe way; no new except arm"
  - "Branch is validated at the destructive use, not in thread_facts or verifier_branch"
requirements-completed: []
duration: 35min
completed: 2026-11-10
status: complete
---

# Phase 03 Plan 19: Branch and worktree guard Summary

Every destructive git operation now runs only on the branch the runner chose (`cf/<id>-<slug>`, or `cf/<id>-<slug>-<run_dir>` for a verifier session) and only on a worktree git itself reports as a linked worktree checked out on that branch (review WR-05).

## Task 1 decision (checkpoint:decision, answered by the operator)

Operator answer: **option-c** (the recommended option): bind the worktree to the guarded branch inside the git client via `git worktree list --porcelain -z`. No `target.worktree_root` config key, no Collaborators change. Task 1 was not re-asked; Tasks 2 and 3 implemented only option-c.

Files listed in the plan only for option-a / option-b, left untouched:
- `src/code_factory/models.py` (TargetConfig)
- `tests/factories.py`
- `tests/test_e2e_pipeline.py`
- `tests/test_smoke_tick.py`

## Tasks

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | Worktree check choice | operator answer, option-c | none |
| 2 | Branch guard before every destructive git operation | 1fd60ec | branches.py, agent.py, publish_pr.py, tick.py, test_stage_branches.py, test_stage_publish.py, test_stage_verifier.py, test_tick_gates.py |
| 3 | Worktree guard (option-c) | eb6c571 | clients/git.py, test_git_client.py |

## What changed

- `stages/branches.py` (imports models and ports only): `task_branch`, `ForeignBranchError(expected, actual)` (a `SourceControlError`, operation "branch guard"), `checked_task_branch`, `checked_verifier_branch`. `task_branch` moved out of `stages/agent.py`, which imports it back.
- Call sites: `PublishExecutor._targets` (prepare and start), `Tick._clean_up` (inside its try, before `clean_up`), `AgentExecutor._release_session` (inside its try). A hostile branch becomes a counted setup failure on prepare, a run error on start, a logged `cleanup failed` with the task kept waiting at the pr gate, and a logged `verifier worktree left behind`; no `push` or `clean_up` reaches the source control.
- `GitClient.clean_up`: after the `_ref` guard it parses `worktree list --porcelain -z`. The main worktree (first record) is refused; a linked worktree on another branch or a detached head is refused with both values named; an unregistered path skips the remove step with an info log `worktree already gone`, and prune, branch delete and remote delete still run. Paths compare by `resolve()`, so a symlinked path matches.
- `GitClient.push`: `symbolic-ref --quiet --short HEAD` must equal the pushed branch; a detached head or another branch raises `SourceControlError("push", ...)` before any push. Vendor output parsing stays in the client; ports and stages unchanged.
- Tests: 12 branch-guard table cases (hostile names including `main`, another task's branch, a suffixed branch, `-f`, `a:main`), publish prepare/start, tick merge cleanup and tick publish (counted setup failure naming the branch), verifier release; 9 real-git client tests (other branch, main worktree, detached clean_up, unregistered directory, already-removed worktree, symlink, push from another branch, detached push, base-branch push).

## Deviations from Plan

None - plan executed exactly as written, with option-c as answered. Two test-only notes:
- `test_push_of_an_unknown_branch_is_a_plain_git_error` still passes but now trips the HEAD check instead of git's own error; its assertion (a `SourceControlError`, not `PushRejected`) holds.
- An unregistered path whose branch is still checked out elsewhere fails at `branch -D` (git refuses a branch in use); the test asserts that safe failure and that the stray directory is untouched.

## Verification

`make verify`: `1628 passed, 5 deselected in 159.92s (0:02:39)`, exit 0 (ruff, format, mypy strict, import-linter, marker scan, pytest). Both commits also passed the pre-commit hook running `make verify`. `uv run pytest tests/test_git_client.py -q -k "other_branch or main_worktree or head"` selects 7 tests, all pass.

## Debt / ideas filed

None filed in this plan.

## Known Stubs

None.

## Threat Flags

None. T-03-19-01..04 are mitigated (branch guard at publish, merge cleanup and verifier release; worktree binding in the git client). T-03-19-05 accepted as planned (refused cleanup keeps a merged task waiting, logged each tick). Residual: a linked worktree left detached (mid-rebase) is refused, so its cleanup waits for a human (stated con of option-c).

## Self-Check: PASSED

- 1fd60ec and eb6c571 found in git log.
- `class ForeignBranchError` in `src/code_factory/stages/branches.py`; `checked_task_branch(` in tick.py and publish_pr.py; `checked_verifier_branch(` in agent.py; `porcelain` in clients/git.py.
