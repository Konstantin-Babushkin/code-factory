---
status: complete
phase: 04-watchdog-alerts-and-debt-feeder
source: [04-VERIFICATION.md]
started: 2026-11-10T21:10:00Z
updated: 2026-11-11T01:45:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Daemon runs once per task store in the live container
expected: `daemon started` / `daemon job finished` for tick and watchdog on schedule; second daemon exits 1 with `daemon skipped: another daemon holds ...`; note `docker stop` behavior (review WR-05)
result: pass
notes: |
  Rebuilt image, recreated container, installed the wheel by hand (see tech debt 2026-11-11-factory-image-lacks-code-factory-and-daemon-logs).
  Daemon started with `docker exec -d`, stdout redirected to a file because exec -d discards it.
  tick every 2 min, watchdog every 5 min, both logged `daemon job finished` exit_code 0.
  Second `factory-daemon` on the same store: `daemon skipped: another daemon holds /factory/uat-store/.daemon.lock`, exit 1.
  SIGTERM to an idle daemon: exited in about 1 s. `docker stop` path and SIGTERM during a running tick not exercised (WR-05 stays open).

### 2. Telegram token scoping in the live container
expected: `grep -c TELEGRAM_BOT_TOKEN` over `/proc/<t3 serve pid>/environ` prints 0; daemon pid prints 1; no token in a tick child. Residual (same uid can read the secret file, review CR-01, L26 D-14) understood and accepted.
result: pass
notes: |
  Real token via the compose secret (/run/secrets/telegram_token): daemon 1, t3 serve 0, PID 1 0.
  CLAUDE_CODE_OAUTH_TOKEN: t3 serve 1, daemon 0.
  A live tick child was not caught (about 0.4 s lifetime); its env stripping is covered by the offline tests only.

### 3. One real Telegram alert, none on the next run
expected: a task parked at a human gate yields exactly one message to `alerts.destination` with the PR link at the final gate; next watchdog run sends nothing and `alerts.jsonl` gains no line
result: pass
notes: |
  T-0001 at discuss:waiting: watchdog `sent 1`, HTTP 200, one ledger line; next run `sent 0, already_sent 1`, ledger unchanged.
  T-0002 at review:waiting: `sent 1`; task.pr_url was https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/3. The code puts pr_url in the alert at the PR gate (watchdog_checks.py:348). The message text was not read in Telegram, so the link in the message is unconfirmed by eye.
  Observed: a transient `Network is unreachable` failed one send (ledger is_sent false, attempt 1) for T-0001 plan:waiting; the task was approved before a retry, so retry-on-next-run was not observed (review WR-02).
  Observed: host infra/factory/secrets/telegram_token was truncated to 0 bytes at 00:30:22Z by something other than this run's commands; the first alert was undeliverable ("TELEGRAM_BOT_TOKEN is not set") until the file was rewritten. Cause unknown.

### 4. t3 ping and t3_unreachable
expected: `make smoke` passes `test_ping_reaches_the_container_server`; with `t3 serve` stopped, one `t3_unreachable` alert per UTC day, none while it is up
result: pass
notes: |
  `pytest -m smoke -k ping`: 1 passed.
  t3 hidden by a bogus HOME (t3 serve itself left running, it is the container's PID 1 child): run 1 `1 findings, 1 sent`, run 2 `1 findings, 0 sent, 2 already sent`, ledger key `t3_unreachable:2026-11-11`; with t3 reachable `0 findings`.

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0
blocked: 0

## Gaps

- T-0002 is parked at review:waiting with draft PR #3 open on the smoke repo; daemon stopped.
