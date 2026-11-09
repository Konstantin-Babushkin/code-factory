---
status: testing
phase: 02-clients
source: [02-VERIFICATION.md]
started: 2026-11-09T00:00:00Z
updated: 2026-11-09T00:00:00Z
---

## Current Test

number: 1
name: Live t3 smoke in the factory container (SC5)
expected: |
  `make factory.up` then `make smoke`: test_thread_lifecycle_in_container and
  test_start_on_taken_branch_fails_inside_t3 pass with real t3 0.1.7. find_thread returns None,
  start_thread yields a thread, show returns a typed ThreadState, GitClient.clean_up removes
  worktree and branch, taken-branch start ends FAILED.
awaiting: user response

## Tests

### 1. Live t3 smoke in the factory container (SC5)
expected: see Current Test (needs docker container and a paid agent run)
result: [pending]

### 2. Telegram smoke pair (informational, roadmap defers it)
expected: with TELEGRAM_BOT_TOKEN and CF_SMOKE_TELEGRAM_CHAT_ID set, `make smoke` delivers a message to the test chat; the bad-token run raises NotifierError with the token absent from error and log records
result: [pending]

## Summary

total: 2
passed: 0
issues: 0
pending: 2
skipped: 0
blocked: 0

## Gaps
