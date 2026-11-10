---
phase: 04-watchdog-alerts-and-debt-feeder
plan: 01
subsystem: watchdog-alerts
tags: [watchdog, alerts, telegram, dedupe-ledger, flock, import-linter]
status: complete

requires:
  - phase: 02-clients
    provides: Notifier port, TelegramClient with redacted errors
  - phase: 03-tick-lifecycle
    provides: lifecycle predicates, task journal, last_tick_at
provides:
  - alerts.py shared delivery (Alert, render_alert, AlertLedger, deliver) with dedupe ledger alerts.jsonl
  - code-only watchdog (tick_silent plus task event alerts) behind `code-factory watchdog`
  - watchdog config block with L19 defaults, alerts.max_send_attempts
  - three new import-linter contracts and the Notifier-importer invariant
affects: [04-02 remaining checks and run_tick, 04-03 debt feeder, 04-04 daemon, 04-05 L26 and docs]

actuals:
  tokens: 19400
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "send then record, at-least-once, under an exclusive flock on the ledger file"
    - "pure check module fed a WatchdogSnapshot by a reader-only shell (StoreView)"
    - "channel is Notifier or NoNotifier(reason): a missing channel is undeliverable, not a failed attempt"

key-files:
  created:
    - src/code_factory/alerts.py
    - src/code_factory/watchdog_checks.py
    - src/code_factory/watchdog.py
    - tests/test_alerts.py
    - tests/test_watchdog.py
    - tests/test_watchdog_checks.py
    - docs/tech_debt/active/2026-11-10-invalid-config-silences-alerts.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/health.py
    - src/code_factory/lifecycle.py
    - src/code_factory/task_store.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/factories.py
    - tests/test_models.py
    - tests/test_lifecycle.py
    - tests/test_task_store.py
    - tests/test_architecture.py
    - docs/design/v0.md
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/resolved/2026-11-09-telegram-no-length-cap.md

key-decisions:
  - "The watchdog is the only alert sender; tick never names Notifier (D-01), enforced by two architecture tests"
  - "watchdog_checks imports lifecycle read predicates (needs_human, waiting_at_pr_gate); the shell reads only through StoreView (logged in L26 by plan 04-05)"
  - "A missing TELEGRAM_BOT_TOKEN becomes NoNotifier: logged per alert, nothing recorded, retry budget untouched"
  - "Unreadable task.yaml alerts once per (directory, sha256 of load message)"

requirements-completed: [ALERT-01, ALERT-02, WATCH-01]

duration: 3 task commits across two executors
completed: 2026-11-10
---

# Phase 4 Plan 01: Watchdog Alerts Summary

`code-factory watchdog` reads the store, finds a silent tick and every task that needs a human, and sends each event to Telegram once through `alerts.deliver()` with a flock-serialized `alerts.jsonl` dedupe ledger.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 tracer | 2504a6b | silent tick alerted once end to end: config, alerts, checks, shell, CLI, contracts |
| 2 | 089a813 | truncation, bounded retry and abandon, ledger flock, missing-token handling, debt filed and resolved |
| 3 | 8a1bec5 | `lifecycle.needs_human`, task event alerts, `read_questions`, reader-only `StoreView`, v0 section 10 and 11 |

## Verification

- `make verify` after task 1 (orchestrator re-run): 1645 passed, 5 deselected.
- After task 2: 1662 passed, 5 deselected (ruff, format, mypy strict, import-linter, marker scan, pytest).
- After task 3: 1701 passed, 5 deselected. The pre-commit hook re-ran `make verify` on both commits and passed.
- Tracer: `tests/test_watchdog.py::test_tracer_watchdog_alerts_a_silent_tick_once` sends exactly one message over two CLI runs.

## Decisions Made

- Alert text: subject (200), stage, status, one evidence line (1000) and the `code-factory show` command; a worst-case message is under 1400 code points and under 4096 UTF-16 units (tested with 4-byte emoji).
- Abandon is logged as one error line (`alert delivery abandoned`) by the failure that reaches `max_send_attempts`; later runs count it as `abandoned` at debug level.
- The ledger lock is taken only when there is something to send through a real channel, so a clean run or a missing channel never creates `alerts.jsonl`.
- Journals and questions are read only for tasks that need a human; an unreadable one is logged (`watchdog input unreadable`, `task_id`, `reason`) and keys the alert `unknown`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Log key `send_failures` instead of `failed`** (task 1)
- **Issue:** the AST guard `test_no_module_outside_status_and_lifecycle_names_a_status` rejects a `"failed"` string literal outside status/lifecycle.
- **Fix:** the `watchdog finished` log carries `send_failures`; the stdout summary text keeps `failed`.
- **Commit:** 2504a6b

**2. [Rule 2 - Missing critical] `WatchdogSnapshot.is_tick_time_readable`** (task 1)
- **Issue:** an unreadable `last_tick_at` must skip tick_silent, not fake "never ticked".
- **Fix:** explicit flag, default True. **Commit:** 2504a6b

**3. [Rule 3 - Blocking] `DEFAULT_MAX_SEND_ATTEMPTS` in models.py; extra `LOG_FIELDS` keys** (task 1)
- **Issue:** the watchdog needs the default when no `alerts:` block exists; the JSON formatter drops unknown extras (debt 2026-11-10-json-log-formatter-drops-extras).
- **Fix:** constant shared by `AlertsConfig` and the shell; `LOG_FIELDS` gained `line`, `already_sent`, `abandoned`, `undeliverable`. **Commit:** 2504a6b

**4. [Rule 3 - Blocking] ruff TRY400 on the abandoned log** (task 2)
- **Fix:** `logger.exception` inside the except block. The traceback carries only the client-redacted detail that the `reason` field already holds.
- **Commit:** 089a813

**5. [Rule 3 - Blocking] `LOG_FIELDS` gained `original_chars`, `kept_chars`** (task 2)
- **Fix:** needed so the `alert truncated` line (lengths only) is not dropped by the formatter. **Commit:** 089a813

**6. [Rule 2 - Missing critical] A `StoreError` from `load_tasks` is logged and treated as empty** (task 3)
- **Issue:** plan covered journal and questions failures only; a failing task directory scan would crash the watchdog.
- **Fix:** `Watchdog._load_tasks` logs `watchdog input unreadable` (source `tasks`) and continues, so tick_silent still alerts. **Commit:** 8a1bec5

**7. [Rule 3 - Blocking] `tests/factories.resume_for`** (task 3)
- **Issue:** `Task` validation requires `resume_status` for held and blocked and forbids it elsewhere; parametrized tests over every status needed a helper. **Commit:** 8a1bec5

### Non-code event

The first task 2 commit attempt was rolled back by pre-commit ("stashed changes conflicted with hook auto-fixes") and left three untracked `docs/ideas/*.md` files staged. They were unstaged by explicit path and the commit was retried unchanged; nothing outside this plan was committed.

## Assumptions Surfaced (operator may overrule)

- `tick_silent` with no `last_tick_at` fires at once with key `tick_silent:never`; a manual `code-factory watchdog` right after `init` alerts once.
- An unreadable `task.yaml` is a failed-type event, alerted once per (directory, load message).
- Evidence is one line (whitespace runs, newlines included, collapse to a space).
- Silence equal to the threshold is not a finding (strict `>`), same as `health.run_health`.

## Tech debt

- Resolved: `docs/tech_debt/resolved/2026-11-09-telegram-no-length-cap.md` (Resolved in: task 2 commit subject; the commit hash is 089a813).
- Filed: `docs/tech_debt/active/2026-11-10-invalid-config-silences-alerts.md` (severity must).

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-04-01-01 (no alert text, questions text or token in logs or ledger) is covered by `test_no_log_or_ledger_line_holds_the_alert_text`; T-04-01-06 by the flock test; T-04-01-02 by the reader-only `StoreView` test and `test_a_task_alert_run_writes_only_the_ledger`.

## Self-Check: PASSED

Verified present: alerts.py, watchdog_checks.py, watchdog.py, test_alerts.py, test_watchdog.py, test_watchdog_checks.py, resolved and active debt files; commits 2504a6b, 089a813, 8a1bec5 in `git log`.
