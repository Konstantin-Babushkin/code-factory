# Telegram send has no 4096-character cap

Severity: must
Status: active
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-05), filed by plan 02-08
Related files:
- src/code_factory/clients/telegram.py:64 (`send`)

## Context
Text longer than the Bot API limit gets HTTP 400 and becomes a `NotifierError`. An alert built from a long `last_message` is therefore lost.

## Why it matters
The alert fails exactly when a long agent message is the thing to report.

## Next step
Revisit when Phase 4 alert wiring starts, or when the first alert is built from `last_message`. Fix: truncate to the Bot API limit with an ellipsis in the client and log the truncation with lengths only, never the text.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
