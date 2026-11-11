---
phase: 04-watchdog-alerts-and-debt-feeder
depth: standard
files_reviewed: 40
status: issues_found
findings:
  critical: 1
  warning: 8
  info: 4
  total: 13
---

# Phase 4 Code Review

Reviewer: gsd-code-reviewer (sonnet), standard depth, diff base `7c12a19`. Reviewer did not run `make verify`; it reproduced WR-01 with a script, all other findings are from reading code. Findings are unverified by the orchestrator. Reviewer confirmed: the Telegram client redacts the token; `without_alert_token` strips it from tick children; `Watchdog` reads only through `StoreView` and writes only `alerts.jsonl`.

## Critical

### CR-01: Telegram token is still readable by agents
**File:** `infra/factory/compose.yaml:17-20`, `infra/factory/start-daemon.sh:21-28`, `infra/factory/entrypoint.sh:33`

Isolation holds only for environment variables. In the same container, as the same uid as agents spawned by `t3 serve`: `/run/secrets/telegram_token` is bind-mounted container-wide and readable by `factory`; `/proc/<daemon pid>/environ` holds `TELEGRAM_BOT_TOKEN`. An agent can read it and message the operator chat as the bot. Comments and `test_daemon_gets_the_telegram_token_and_no_claude_token` claim isolation that does not exist.

Orchestrator note: `docs/architecture/decision_log.md:1071` (L26, D-14) already records that agents run as the same uid and can read `/run/secrets/telegram_token` (residual of L10). So the residual is a logged, accepted decision; remaining defect is only whether code comments and the test name overclaim "isolation". Treat as warning-level unless the operator wants a separate uid/service.

**Fix:** run the alert sender as its own compose service or uid, sole holder of the secret, sharing `factory-data`. Or drop the isolation claim from comments/tests. Either way needs a decision-log entry.

## Warnings

### WR-01: Torn ledger tail makes the next alert fire twice
**File:** `src/code_factory/alerts.py:129-140`

`record()` appends without checking the file ends in `\n`. After a crash mid-write the next record is glued to the partial line, fails validation, and the sent alert is invisible. Reproduced: `deliver` returned `sent=1` on two consecutive runs. `test_a_torn_last_ledger_line_keeps_earlier_records` never runs a second pass.

**Fix:** inside `exclusive()`, check the last byte and write `"\n"` first if absent. Extend the test to deliver twice.

### WR-02: Short Telegram outage permanently drops alerts
**File:** `src/code_factory/alerts.py:195-198`

Failures counted per key, never reset. Defaults (5 attempts, 5 min watchdog): ~25 min of trouble abandons every pending alert for good; only alarm is a log line, over the broken channel. HTTP 429 burns attempts (no `Retry-After`).

**Fix:** back off between attempts or count time-spread attempts; do not count 429; log failure detail every attempt.

### WR-03: False "task unreadable" alert while a task is being created
**File:** `src/code_factory/watchdog.py:257-264`, `src/code_factory/task_store.py:320-334`, `src/code_factory/watchdog_checks.py:370`

Watchdog calls `load_tasks()` without the tick lock. `create_task` does `mkdir` first, `task.yaml` last. A load in that window yields `TaskLoadError`, becomes an `unreadable:<name>:<digest>` alert, recorded as sent, never re-evaluated. Partially written journal line is a similar hazard.

**Fix:** build the task dir under a temp name and `rename`; or require two consecutive passes before alerting.

### WR-04: Unreadable journal or `last_tick_at` silently disables checks
**File:** `src/code_factory/watchdog.py:186-193, 266-271`, `src/code_factory/watchdog_checks.py:91-92, 143`

Unreadable `last_tick_at` makes `tick_silent` return `None` (dead-man switch off, only a log line). Missing journal entry makes `entered=None` and `stuck_in_state` skips the task, exactly when a crash lost a journal line. Same `unknown` value in the alert key, so a repaired journal duplicates the alert.

**Fix:** emit a `tick_silent` finding with its own key when unreadable; fall back to `created_at` or `task.yaml` mtime for missing `entered`.

### WR-05: Daemon unsupervised, never receives `docker stop`
**File:** `infra/factory/entrypoint.sh:34-36`, `src/code_factory/daemon.py:84-86`

`factory-daemon &` then `exec "$@"`: tini signals only PID 1's direct child, so daemon SIGTERM handling is never used; SIGKILL mid-tick or mid-send. No restart on crash, and the watchdog lives inside it, so alerting dies silently. If SIGTERM arrived, `join()` waits for in-flight child (up to 40 min), signal not forwarded. `start-daemon.sh` exits 0 when `factory.yaml` is missing; nothing retries later.

**Fix:** supervise the daemon (own service or restart loop), forward SIGTERM to the running job, signal the whole group (tini `-g`).

### WR-06: `retry_loop` check effectively dead or noisy
**File:** `src/code_factory/watchdog_checks.py:160-178`

Every path reaching `stage_attempts[stage] >= max_attempts` sets `FAILED` (`lifecycle.py:299, 359, 387`) and `FAILED` tasks are skipped. Fires only for a `HELD` task held from `FAILED`, which the operator knows about. `FAILED` already alerts via `task_event_alerts`.

**Fix:** alert on `count >= limit - 1` for non-failed tasks, or remove the check.

### WR-07: Debt feeder has no failure-streak brake
**File:** `src/code_factory/debt_feeder.py:148-184`

A `FAILED` debt task is not `is_conveyor_work`, so the next tick feeds the next item. Systemic failure burns the backlog and daily budget, one alert per task. Skipped or oversized items log a warning every tick.

**Fix:** no feed while any debt-kind task is `FAILED`/`BLOCKED`, or after N consecutive failures; log oversized items once.

### WR-08: Process timeout kills only the direct child
**File:** `src/code_factory/process.py:97-113`

`subprocess.run(timeout=)` kills only `code-factory tick`/`watchdog`, orphaning `t3`, `git`, `gh`. Daemon and watchdog `run_tick` rely on these timeouts.

**Fix:** `Popen(start_new_session=True)` and `os.killpg` on timeout.

## Info

### IN-01: Daemon scheduling uses wall-clock time
**File:** `src/code_factory/daemon.py:29-36, 91-95` — backward clock step stalls a job. Use `time.monotonic`.

### IN-02: Duplicate `except` bodies, misleading name
**File:** `src/code_factory/watchdog.py:99, 220-229` — `AgentIDEUnavailable` and `AgentIDEError` handlers log identical lines; `has_ticked` is computed before the tick runs, `will_tick` is accurate.

### IN-03: Base sha never logged
**File:** `src/code_factory/cli.py:62-113`, `src/code_factory/clients/git.py:104` — `LOG_FIELDS` omits `base_ref`/`base_sha`; "debt task created" omits the sha `debt_brief` pins.

### IN-04: Alert text is unredacted agent output
**File:** `src/code_factory/watchdog_checks.py:352, 370-376` — `questions.md` and unreadable-task message go to Telegram verbatim (clipped, not redacted); `secret_values` redaction is available but not applied in `render_alert`.
