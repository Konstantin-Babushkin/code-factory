---
phase: 02-clients
plan: 05
subsystem: clients
tags: [git, rebase, worktree, force-with-lease, redaction, real-temp-repos]
requires:
  - phase: 02-clients
    provides: models Clean/Conflict, process.run/redact/failure_detail/secret_values, tests/stubs.py, tests/redaction.py (plan 02-02)
provides:
  - GitClient: rebase, continue_rebase, abort_rebase, rebase_in_progress, commit_leftovers, push, clean_up, from_environ
  - GitError and PushRejected (git has no port, P2-D17)
  - tests/test_git_client.py with a bare-origin, clone and task-worktree fixture
affects: [02-07, 03]
actuals:
  tokens: 7500
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns: [paths in argv via -C so a docker exec prefix works, GIT_TERMINAL_PROMPT=0 and GIT_EDITOR=true, resumable conflict state, already-gone markers per cleanup step, wrapper-script fault injection around real git]
key-files:
  created:
    - src/code_factory/clients/git.py
    - tests/test_git_client.py
  modified: []
key-decisions:
  - "A conflict is a typed result and the rebase stays in progress; rebase on an in-progress worktree replays the same Conflict"
  - "continue_rebase scans unmerged files for conflict markers and stages nothing while any remain"
  - "push is always --force-with-lease; [rejected] or stale info in stderr becomes PushRejected"
  - "clean_up order is worktree remove, worktree prune, branch -D, remote delete; each step tolerates only its own already-gone message"
requirements-completed: [CLIENT-01, CLIENT-05, SEC-01]
status: complete
---

# Phase 2 Plan 05: GitClient Summary

`GitClient` drives the runner's git topology (rebase with typed clean/conflict outcomes and resumable conflict state, leftover commit, lease-only push, idempotent cleanup) and is tested only against real bare-origin, clone and worktree repos in temp dirs, with redacted errors.

## Commits

- 790bd3f feat(02-05): rebase a task worktree onto its base (Task 1 tracer, human-approved)
- 7a57f4e feat(02-05): keep rebase conflicts resumable (Task 2)
- 51f3c21 feat(02-05): commit leftovers, push with lease and clean up (Task 3)

## What was built

- Task 1: constants, `GitError`/`PushRejected`, constructor, `from_environ`, `_run`/`_ref`, `rebase_in_progress`, clean `rebase`.
- Task 2: `rebase` conflict branch and replay, `continue_rebase` (marker scan, stage, no editor), `abort_rebase` no-op when idle. 21 tests at that point.
- Task 3: `commit_leftovers` (`--message=<message>`, hooks run), `push` (`--force-with-lease`, `PushRejected`), `clean_up` (four ordered steps). 44 tests total in `tests/test_git_client.py`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits folded into GREEN commits**
- **Found during:** all three tasks
- **Issue:** the pre-commit hook runs `make verify`, so a failing-tests-only `test(02-05)` commit cannot land, and `--no-verify` was forbidden for this run.
- **Fix:** wrote tests first, confirmed they fail, committed tests and implementation together (same trade as 02-02 to 02-04).
- **Commit:** 790bd3f, 7a57f4e, 51f3c21

**2. [Rule 1 - Plan assumption wrong] Empty-after-resolution commit is dropped, not an error**
- **Found during:** Task 2
- **Issue:** the plan expected `continue_rebase` to raise when a resolution equals base (empty commit). Real git 2.43 drops the now-empty commit and finishes the rebase.
- **Fix:** test asserts `Clean()` and HEAD equal to `main`. The loud `GitError` path stays for any other non-zero `rebase --continue` without unmerged files, covered by a wrapper-script test.
- **Commit:** 7a57f4e

**3. [Rule 3 - Blocking] Lint-driven shape changes**
- TRY003 on literal exception text led to `CONTINUE_OPERATION`, `ABORT_OPERATION`, `NO_REBASE_DETAIL` constants; SIM117/PT012 led to flatter test blocks and operation functions passed as parameters.

**4. [Rule 1 - Bug] Order-dependent log assertion**
- **Found during:** Task 2 full-suite run
- **Issue:** `caplog.records` also held the first `rebase` call's records when another test had already set the logger level to INFO, so "finished not in messages" failed only in the full suite.
- **Fix:** `caplog.clear()` before the replayed call.
- **Commit:** 7a57f4e

**5. Tracer gate**
- The human approved the tracer before this continuation; no further checkpoint raised. Not run in a worktree (sequential on the main tree).

**6. [Rule 2 - extra branch coverage] Fault-injection tests**
- `failing_git` wraps real git in a shell script that fails on one subcommand, so every error branch (`add`, `status`, `rev-parse`, `diff`, `rebase --continue`, `rebase --abort`, each `clean_up` step) has a test.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-40 (secret in stderr redacted, parametrized over push and clean_up plus `from_environ` secrets), T-02-41 (`-x` refs rejected before git runs, dash message committed as text), T-02-42 (lost lease against a second clone gives `PushRejected`, remote unchanged), T-02-43 (fixed order, only already-gone messages tolerated, other failures raise), T-02-44 (markers keep the rebase unstaged), T-02-45 (non-interactive env asserted from a recording stub) are implemented and tested.

## Verification

- `make verify`: 816 passed; ruff, mypy strict, import-linter and marker scan clean.
- `grep -c '"--force-with-lease"'` = 1, `grep -c '"--force"'` = 1 (worktree remove only), `import subprocess` absent in `clients/git.py`.
- Debt filed: none. clean_up and live-remote behavior beyond a local bare origin are covered by the 02-07 smoke.

## Self-Check: PASSED

`src/code_factory/clients/git.py` and `tests/test_git_client.py` exist; commits 790bd3f, 7a57f4e, 51f3c21 are in `git log`.
