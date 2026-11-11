---
phase: 04-watchdog-alerts-and-debt-feeder
plan: 04
subsystem: daemon-scheduler
tags: [daemon, scheduler, threading, flock, docker, secrets, telegram]
status: complete

requires:
  - phase: 04-watchdog-alerts-and-debt-feeder
    provides: process.run_attached, without_alert_token, watchdog command (plan 04-02); debt feeder inside tick (plan 04-03)
provides:
  - "`code-factory daemon`: tick and watchdog as timed subprocesses on their own schedules, read from factory.yaml once at start"
  - "`.daemon.lock` flock (one daemon per task store) and a shared `_exclusive_lock` helper"
  - "`factory-daemon` start script: Telegram token reaches only the daemon and its watchdog runs"
  - "entrypoint background line, compose `telegram_token` secret, `CODE_FACTORY_TASKS_DIR`, `make factory.daemon`"
affects: [04-05 live container proof of the token scoping and the L26 entry]

actuals:
  tokens: 36000
  tasks: 2
  commits: 2

tech-stack:
  added: []
  patterns:
    - "one thread per job, each blocking in process.run_attached with its own timeout"
    - "pure next_due / wait_seconds, I/O only in run_job"
    - "start script uses shell builtins only, so a test can run it with a bare PATH"

key-files:
  created:
    - src/code_factory/daemon.py
    - tests/test_daemon.py
    - tests/test_infra_daemon_start.py
    - infra/factory/start-daemon.sh
    - docs/tech_debt/active/2026-11-10-daemon-death-undetected.md
  modified:
    - src/code_factory/cli.py
    - src/code_factory/task_store.py
    - tests/test_task_store.py
    - tests/test_architecture.py
    - infra/factory/entrypoint.sh
    - infra/factory/compose.yaml
    - infra/factory/Dockerfile
    - Makefile
    - docs/design/v0.md
    - docs/tech_debt/INDEX.md

key-decisions:
  - "One daemon thread per job; a hung run is killed by the job timeout and never delays the other job"
  - "factory.yaml is read once at daemon start; a config change needs a daemon restart"
  - "Watchdog child timeout is tick.timeout_minutes + 10 because it may run one tick"
  - "Token lives in the daemon process env; tick child gets it stripped; t3 serve env never has it"
  - "Dead daemon is filed as debt, not handled in this plan"

requirements-completed: [SCHED-01, SECRET-01]

duration: 2 task commits, one executor
completed: 2026-11-10
---

# Phase 4 Plan 04: Daemon Scheduler Summary

`code-factory daemon` now runs `tick` and `watchdog` inside the container on the intervals in factory.yaml, each as a killable subprocess in its own thread, and the Telegram token is wired as a container secret that only the daemon and its watchdog runs see.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 tracer | 4e7791a | `daemon.py` (Job, next_due, wait_seconds, JobOutcome, run_job, Daemon); `daemon` CLI command and `daemon_jobs`; `.daemon.lock` via shared `_exclusive_lock`; AST import allowlist test; v0 sections 9 and 10 |
| 2 | d761436 | `start-daemon.sh` (installed as `factory-daemon`), entrypoint `factory-daemon &`, compose secret and env, Dockerfile COPY, `make factory.daemon` and empty-secret step in `factory.up`, v0 section 12, debt item |

## Verification

- `make verify` after task 2: 1918 passed, 6 deselected (the pre-commit hook re-ran `make verify` on both commits and passed).
- Tracer: `tests/test_daemon.py::test_tracer_daemon_runs_both_commands_as_subprocesses_with_scoped_tokens` runs real stub subprocesses through `Daemon`; tick lines show `none`, watchdog lines show the token; the whole file runs in about 2 s.
- Timeout: a tick stub that sleeps is killed at 0.5 s, logged `daemon job failed` with `timed out`, run again, and the watchdog keeps running meanwhile.
- Start script: env scoping proved with a stub `code-factory` and a bare PATH (token present, Claude token absent, empty token file, three no-start cases with one stderr line each). `sh -n` passes for both scripts. `docker compose config` accepts the new secret and env.
- Not done here by design: live `/proc/<pid>/environ` check and a real container run belong to plan 04-05.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `logger.exception` instead of `logger.error` for a process start failure**
- **Issue:** ruff TRY400 rejects `logger.error` inside an except handler.
- **Fix:** `logger.exception`, the repo's existing convention (alerts, tick, watchdog). The record is still level error; it now carries a traceback.
- **Commit:** 4e7791a

**2. [Design] Extra log field `interval_seconds`**
- **Reason:** `daemon started` must show each job's interval; `LOG_FIELDS` gained `interval_seconds` next to `job`.

**3. [Process] Tracer implementation was written before its tests**
- The tests were written right after the implementation and passed on the first run, so no red phase was observed for task 1. Task 2 likewise wrote the script and the tests together.

No other deviations.

## Assumptions Surfaced (operator may overrule)

All taken from the plan:

- One thread per job, each blocking in `process.run_attached`.
- factory.yaml is read once at daemon start; restart the daemon after an edit.
- Watchdog child timeout is `tick.timeout_minutes + 10`.
- Token lives in the daemon's env so it can hand it to the watchdog child; same-uid access to `/run/secrets/telegram_token` is the accepted L10 residual (to be logged in L26 by plan 04-05).
- The image does not contain code-factory yet (DOG-01, Phase 5); until then the operator installs a build into the container and runs `make factory.daemon`. The entrypoint line is a no-op that exits 0 with one stderr line while code-factory is missing.

Choices made here:

- `daemon_jobs` makes the tasks dir absolute; `Daemon.run` logs `daemon started` per job before the threads start.
- The start script reads the token with the `read` builtin and only exports a non-empty value, so a file holding just a newline counts as no token.
- `handle_daemon` loads the config before taking the lock, then restores the previous SIGTERM and SIGINT handlers on exit, so tests and callers are not left with the daemon's handlers.
- The task-1 lock helper `_exclusive_lock` is a private context manager on `TaskStore`; `tick_lock` and `daemon_lock` return it by name.

## Tech debt

Filed: `docs/tech_debt/active/2026-11-10-daemon-death-undetected.md` (must; INDEX row added). Resolved: none.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-04-04-01/02: token split proved by the stub tests (tick env without token, watchdog env with it, start script with Claude token unset); the live check is plan 04-05. T-04-04-04: per-job timeout kills the child and jobs run in separate threads, tested. T-04-04-06: second daemon refused, tested at the store and CLI level. T-04-04-07: argv is a fixed tuple built in `daemon_jobs`, no shell.

## Self-Check: PASSED

Verified present: src/code_factory/daemon.py, tests/test_daemon.py, tests/test_infra_daemon_start.py, infra/factory/start-daemon.sh (mode 100755), the debt item and its INDEX row; commits 4e7791a and d761436 in `git log`.
