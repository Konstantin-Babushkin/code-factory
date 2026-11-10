---
status: testing
phase: 04-watchdog-alerts-and-debt-feeder
source: [04-VERIFICATION.md]
started: 2026-11-10T21:10:00Z
updated: 2026-11-10T21:10:00Z
---

## Current Test

number: 1
name: Daemon runs once per task store in the live container
expected: |
  After `make factory.up`, `code-factory init`, `CODE_FACTORY_TASKS_DIR` set and `make factory.daemon`, `docker logs factory` shows `daemon started` and `daemon job finished` for tick and watchdog on schedule. A second `make factory.daemon` exits 1 with `daemon skipped: another daemon holds ...`.
awaiting: user response

## Tests

### 1. Daemon runs once per task store in the live container
expected: `daemon started` / `daemon job finished` for tick and watchdog on schedule; second daemon exits 1 with `daemon skipped: another daemon holds ...`; note `docker stop` behavior (review WR-05)
result: [pending]

### 2. Telegram token scoping in the live container
expected: `grep -c TELEGRAM_BOT_TOKEN` over `/proc/<t3 serve pid>/environ` prints 0; daemon pid prints 1; no token in a tick child. Residual (same uid can read the secret file, review CR-01, L26 D-14) understood and accepted.
result: [pending]

### 3. One real Telegram alert, none on the next run
expected: a task parked at a human gate yields exactly one message to `alerts.destination` with the PR link at the final gate; next watchdog run sends nothing and `alerts.jsonl` gains no line
result: [pending]

### 4. t3 ping and t3_unreachable
expected: `make smoke` passes `test_ping_reaches_the_container_server`; with `t3 serve` stopped, one `t3_unreachable` alert per UTC day, none while it is up
result: [pending]

## Summary

total: 4
passed: 0
issues: 0
pending: 4
skipped: 0
blocked: 0

## Gaps
