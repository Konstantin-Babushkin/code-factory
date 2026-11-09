---
phase: 02-clients
plan: 03
subsystem: clients
tags: [t3, agent-ide, thread-status, redaction, stub-executables, fixtures]
requires:
  - phase: 02-clients
    provides: T3Client skeleton, ports, models, process.run/redact, tests/stubs.py, tests/redaction.py (plan 02-02)
provides:
  - T3Client.show, find_thread, start_thread, send (the whole AgentIDE port)
  - first-match-wins t3 status mapping to ThreadStatus, unknown status is a typed error
  - tests/stubs.py Route, DispatchStub, make_dispatch_stub (multi-call routed stub executable)
  - tests/fixtures/t3 with a provenance README
affects: [02-06, 02-07]
actuals:
  tokens: 12500
  tasks: 3
  commits: 4
tech-stack:
  added: []
  patterns: [private pydantic vendor models with aliases and extra=ignore, routed stub executable, title-word-or-branch thread lookup]
key-files:
  created:
    - tests/test_t3_client.py
    - tests/test_stubs.py
    - tests/fixtures/t3/README.md
    - docs/tech_debt/active/2026-11-09-t3-fixtures-partly-derived.md
    - docs/tech_debt/active/2026-11-09-find-thread-scan-limit.md
  modified:
    - src/code_factory/clients/t3.py
    - tests/stubs.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "find_thread skips a thread that vanishes between list and show (ThreadNotFound) instead of failing the lookup"
  - "Unknown t3 status is clipped to 40 chars and redacted inside the AgentIDEError detail"
requirements-completed: [CLIENT-02, CLIENT-05, SEC-01]
status: complete
---

# Phase 2 Plan 03: T3Client show, find, start, send Summary

`T3Client` now implements the full `AgentIDE` port against the t3 CLI: typed `ThreadState` from `thread show`, replay-safe `start_thread` guarded by a title-or-branch `find_thread`, and `send` over stdin, all proven through stub `t3` executables with recorded or labelled-derived fixtures.

## Commits

- f209558 feat(02-03): show a t3 thread as ThreadState (Task 1 tracer)
- 0029a9e feat(02-03): map t3 thread status and errors (Task 2)
- 4d57485 feat(02-03): find, start and send t3 threads (Task 3)
- 43d0a0a docs(02-03): record t3 fixture and thread-scan debt (Task 3 debt)

## What was built

- Task 1: private vendor models (`_ThreadDetail`, `_ShowReply`, `_Message`; snake_case fields with `Field(alias=...)`, `extra="ignore"`), `show`, `_thread_status`. The tracer ran the recorded idle show fixture through the real subprocess boundary.
- Task 2: 14-row mapping table plus the unknown-status case, derived busy/waiting/failed/preparing fixtures, `ThreadNotFound` from `_failure`, timeout, missing binary, shape and naive-timestamp errors, redaction.
- Task 3: `find_thread` (list, first 50, title first word then `show.branch`), `start_thread` (pre-check raises `ThreadBranchTaken`, `--flag=value` argv, message on stdin), `send` (delivery logged and dropped), `make_dispatch_stub` with its own self-test, structural `AgentIDE` proof test, two tech-debt items.

## Fixtures

Recorded 2026-11-09 from the live `factory` container (t3 v0.1.7), ids replaced by placeholders, message text trimmed: `thread_list.json`, `thread_show_idle.json`, `err_thread_gone.txt`, `err_send_not_found.txt`, `err_project_missing.txt`. `err_server_down.txt` is the text recorded 2026-11-06 per the plan.

Derived (labelled in the README, debt filed): `thread_show_busy.json`, `thread_show_waiting.json`, `thread_show_failed.json`, `thread_show_preparing.json`, `thread_start.json`, `thread_send.json`.

## Verification

`make verify`: `718 passed in 28.49s`, ruff lint and format, mypy strict, lint-imports and marker scan clean. Every commit passed the pre-commit hook. `-k mapping`: 16 passed; `-k "find_thread or start_thread or send"`: 21 passed. Acceptance greps: no `--wait` in t3.py, `self.find_thread(` inside `start_thread`, no vendor keys outside clients/t3.py, no token/secret/bearer words in fixtures, INDEX has both new rows.

## Deviations from Plan

### Execution-mode deviations

**1. [Orchestrator override] No separate RED commits.** The plan's red_policy wants `--no-verify` test-only commits in a worktree. This was a sequential run on main with the hook running `make verify`, so a failing-tests-only commit cannot land. For each task the tests were written first and run to a confirmed failure (Task 1: `show` missing, 2 failed; Task 2: ThreadNotFound case failed; Task 3: 21 failed), then committed with the implementation.

### Auto-fixed Issues

**2. [Rule 3 - Blocking] Task 1 already contains the whole `_thread_status` mapping.** As the plan specifies, the full mapping and the unknown-status error landed in Task 1, so the Task 2 mapping rows passed on arrival; only the ThreadNotFound case was a real RED there.

**3. [Rule 1 - Robustness] Vanished thread during lookup.** `find_thread` catches `ThreadNotFound` from the per-thread `show` and continues, since a thread deleted between list and show cannot own the branch. Covered by a test. Commit 4d57485.

**4. [Test infra] `tests/test_stubs.py` added.** The dispatch stub self-test lives in its own file next to `tests/stubs.py` rather than inside `test_t3_client.py`; it is not in the plan's file list.

**5. [Lint] ruff B009 / PT012 and mypy.** Log record extras are read with `vars(record)[...]`; the redaction test takes typed attempt functions instead of a lambda dict.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-20..25 covered by tests: secret redaction in show/list/start/send errors and logs, message text absent from argv and log records, fixed `unexpected output shape` detail, `--worktree=-x` stays one argument, `ThreadBranchTaken` pre-check without a start call, scan bounded at 50 with `count` logged.

## Debt / ideas filed

- docs/tech_debt/active/2026-11-09-t3-fixtures-partly-derived.md (must)
- docs/tech_debt/active/2026-11-09-find-thread-scan-limit.md (must)

## Self-Check: PASSED

Files exist: clients/t3.py, tests/test_t3_client.py, tests/test_stubs.py, tests/stubs.py, tests/fixtures/t3/README.md, both debt files. Commits f209558, 0029a9e, 4d57485, 43d0a0a exist.
