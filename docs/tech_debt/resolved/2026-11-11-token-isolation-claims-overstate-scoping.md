# Comments and a test name claim token isolation that only holds for environment variables

Severity: nice
Effort: low
Status: resolved
Resolved in: docs(security): scope token isolation claims to the environment
Date: 2026-11-11
Source: phase 04 code review CR-01, phase 04 security audit
Related files:
- infra/factory/entrypoint.sh (comment "never do")
- infra/factory/start-daemon.sh (header comment)
- tests/test_infra_daemon_start.py (`test_daemon_gets_the_telegram_token_and_no_claude_token`)
- docs/architecture/decision_log.md (L26 D-14 residual)

## Context
Scoping keeps the Telegram token out of the environment of `t3 serve` and its agents. An agent running as the same uid can still read `/run/secrets/telegram_token` and `/proc/<daemon pid>/environ`. L26 D-14 names only the first. Comments and the test name read as full isolation.

## Why it matters
The operator reads "never has it" as a security boundary it is not.

## Next step
Reword the comments and test name to "not in the environment", and add `/proc/<daemon pid>/environ` to the D-14 residual. A real boundary needs a separate uid or service for the alert sender (new decision).
