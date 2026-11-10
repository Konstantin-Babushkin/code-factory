# Telegram send has no 4096-character cap

Severity: must
Status: resolved
Resolved in: plan 04-01 commit "feat(04-01): bound alert delivery with truncation, retries and a lock"
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-05), filed by plan 02-08
Related files:
- src/code_factory/clients/telegram.py:64 (`send`)

## Context
Text longer than the Bot API limit gets HTTP 400 and becomes a `NotifierError`. An alert built from a long `last_message` is therefore lost.

## Resolution
The cap lives in `alerts.render_alert` (evidence 1000, subject 200 code points, one ellipsis, truncation logged with lengths only). Every alert goes through `alerts.deliver`, which `test_only_alerts_watchdog_and_cli_import_the_notifier_port` enforces.

## Why it matters
The alert fails exactly when a long agent message is the thing to report.

## Next step
Revisit when Phase 4 alert wiring starts, or when the first alert is built from `last_message`. Fix: truncate to the Bot API limit with an ellipsis in the client and log the truncation with lengths only, never the text.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
