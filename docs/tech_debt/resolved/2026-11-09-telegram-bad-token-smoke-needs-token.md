# Telegram bad-token smoke test requires a real token it does not use

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-12, operator-run smoke only; the operator always sets both variables
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-07), filed by plan 02-08
Related files:
- tests/test_smoke_telegram.py:18 (`smoke_chat_id`)

## Context
`smoke_chat_id()` skips unless `TELEGRAM_BOT_TOKEN` is set, though the bad-token test uses a fake token and needs only the chat id.

## Why it matters
The bad-token smoke is skipped on a machine that could run it.

## Next step
Revisit when the next edit of `tests/test_smoke_telegram.py` or the next operator smoke run. Fix: split the skip condition so the bad-token test does not require the token variable.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
