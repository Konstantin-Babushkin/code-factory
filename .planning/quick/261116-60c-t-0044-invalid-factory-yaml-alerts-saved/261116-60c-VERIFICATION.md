---
phase: quick-261116-60c
verified: 2026-11-16T05:00:00Z
status: passed
score: 9/9 must-haves verified
behavior_unverified: 0
---

# T-0044 Verification Report

**Goal:** an invalid factory.yaml still alerts the saved destination; the daemon starts with default intervals.
**Commit verified:** 4dec256 (one commit; code, tests, L40, overview, debt rename).
**Status:** passed

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Valid config with alerts leaves alerts_destination.json (check 1); unchanged destination not rewritten | VERIFIED | Check 1 printed `12345`. `SavedAlerts.save` compares bytes and returns False when equal (alerts.py). |
| 2 | Valid config without alerts removes the file, exit 0 (check 4) | VERIFIED | Check 4 printed `exit=0`, `absent`. |
| 3 | ConfigError: no checks/tick, one alert keyed `config_invalid:<sha12>`, summary line, exit 1 (check 2) | VERIFIED | Check 2 printed `exit=1`, `watchdog: factory.yaml invalid, 0 sent, 0 already sent, 0 failed, 0 abandoned, 1 undeliverable`, then `1` (destination_source saved). `_report_invalid_config` returns before `_check`/tick. Test `test_invalid_config_runs_no_checks_and_no_tick` passes. |
| 4 | Same error not re-sent; new error re-sent | VERIFIED | Tests `test_invalid_config_alerts_the_saved_destination_once` and `test_invalid_config_with_a_new_error_alerts_again` pass. Both go through `deliver()` with the shared ledger. |
| 5 | No saved destination gives undeliverable, destination_source=none, no file created (check 3) | VERIFIED | Check 3 printed `exit=1`, `1`, `1`. The tasks dir held only factory.yaml, out and err, so no alerts_destination.json was created. |
| 6 | "watchdog config unreadable" log carries reason and destination_source | VERIFIED | `"destination_source"` is in `LOG_FIELDS` in cli.py. Checks 2 and 3 grep it from stderr JSON. |
| 7 | Daemon on a broken factory.yaml logs "daemon config unreadable" and starts tick 120 s, watchdog 300 s (check 5) | VERIFIED | Check 5 printed `1`, `"job": "tick", "interval_seconds": 120` and `"job": "watchdog", "interval_seconds": 300`. The fallback is `TickConfig(), WatchdogConfig()` in `handle_daemon`. |
| 8 | Tick still refuses a broken factory.yaml (exit 1) | VERIFIED | The commit does not touch tick code. The existing tick tests (`test_an_invalid_config_refuses_the_tick_and_changes_nothing`, `test_tick_dry_run_with_invalid_config_exits_1`, `test_status_with_invalid_config_fails_loudly`) are in the `-k invalid_config` run and pass. |
| 9 | Debt resolved and moved, L40 present, make verify green | VERIFIED | Check 7 printed `Status: resolved`, a `Resolved in:` line, `moved` (git shows the rename active to resolved). Check 8 printed 3. L40 is at decision_log.md:1907. overview.md bullets updated. The executor reported `make verify` exit 0 with 2660 passed; it was not re-run, as instructed. |

**Check 6:** `uv run pytest tests -k invalid_config -q` printed `13 passed, 2653 deselected`, with no failures. 9 of the 13 are new tests, all with `invalid_config` in the name. The other 4 are the existing tick/status tests.

## Artifacts and wiring

| Artifact | Status | Details |
|----------|--------|---------|
| `alerts.py` SavedAlerts and SAVED_ALERTS_FILE | VERIFIED | Real load/save/clear. Atomic write through `write_text_atomic`. Missing file returns None silently. Corrupt file gives a warning and None. |
| `watchdog_checks.config_invalid_alert` | VERIFIED | sha256[:12] key, subject "factory.yaml invalid", evidence = message. |
| `watchdog.py` | VERIFIED | `_remember_alerts` (save/clear, OSError logged and continues), `_report_invalid_config`, `WatchdogReport.is_config_invalid`. |
| `cli.py` | VERIFIED | `notifier_for(AlertsConfig \| None)`, `handle_watchdog` invalid line and exit 1, `daemon_jobs(tick, watchdog, ...)`, fallback in `handle_daemon`. `main` passes `SavedAlerts(tasks_dir / SAVED_ALERTS_FILE)` to Watchdog. |

Key links all confirmed in the diff: Watchdog calls SavedAlerts save/clear/load, the invalid alert goes through `deliver()` with the shared ledger, and `destination_source` is whitelisted in `LOG_FIELDS`.

## Anti-patterns

None found in the diff (no TODO/FIXME/XXX markers, no stubs).

## Observations (non-blocking)

- The debt file's `Resolved in:` line names the commit subject, not a sha. This follows the repo convention (see `2026-11-06-run-failed-redispatch-gap.md`) and the plan, and a sha cannot be known before the commit.
- The daemon fallback uses `logger.exception`, so the error log carries a traceback. The message and `reason` match the spec.

## Gaps

None.
