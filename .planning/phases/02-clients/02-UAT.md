---
status: partial
phase: 02-clients
source: [02-VERIFICATION.md]
started: 2026-11-09T00:00:00Z
updated: 2026-11-09T00:00:00Z
---

## Current Test

number: 2
name: Telegram smoke pair (informational)
expected: |
  With TELEGRAM_BOT_TOKEN and CF_SMOKE_TELEGRAM_CHAT_ID set, `make smoke` delivers a message to the test chat; the bad-token run raises NotifierError with the token absent.
awaiting: operator shell with the Telegram env vars

## Tests

### 1. Live t3 smoke in the factory container (SC5)
expected: see Current Test (needs docker container and a paid agent run)
result: pass — 2026-11-09, `make smoke`: 2 passed (t3 lifecycle, taken branch). First run found two defects (already-exists on stdout; wrong null-branch assumption), fixed in 568fad4; probes recorded in L23

### 2. Telegram smoke pair (informational, roadmap defers it)
expected: with TELEGRAM_BOT_TOKEN and CF_SMOKE_TELEGRAM_CHAT_ID set, `make smoke` delivers a message to the test chat; the bad-token run raises NotifierError with the token absent from error and log records
result: [pending]

## Summary

total: 2
passed: 1
issues: 0
pending: 1
skipped: 0
blocked: 0

## Gaps
