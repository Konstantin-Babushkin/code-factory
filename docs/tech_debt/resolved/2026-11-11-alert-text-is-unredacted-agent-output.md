# Alert text carries agent-written text to Telegram unredacted

Severity: must
Effort: low
Status: resolved
Resolved in: commit "fix(alerts): redact env secrets from alert text before sending"
Date: 2026-11-11
Source: phase 04 code review IN-04, confirmed by the phase 04 security audit (no registered threat covers the Telegram payload)
Related files:
- src/code_factory/watchdog_checks.py (questions.md and unreadable-task evidence)
- src/code_factory/alerts.py (`render_alert`)

## Context
`questions.md`, the unreadable-task message and `last_error` go into the alert text clipped (200/1000 characters) but not redacted. `secret_values` redaction exists and is applied to logs and the ledger, not to the rendered message.

## Why it matters
An agent that echoes a secret into `questions.md` sends it to the operator chat. Telegram history is not a place secrets should land.

## Next step
Apply `secret_values(environ)` redaction in `render_alert` before clipping, with a test that a token-shaped value in `questions.md` never reaches the sent text.
