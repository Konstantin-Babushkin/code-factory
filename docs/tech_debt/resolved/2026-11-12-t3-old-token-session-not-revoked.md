# An old T3 MCP token session can stay valid after a re-mint

Severity: must
Effort: low
Status: resolved
Date: 2026-11-12
Resolved in: T-0025 commit "fix(t3): revoke an old token session found late by its client label"
Source: T-0009 (task threads carry live status in T3, L29)
Related files:
- src/code_factory/clients/t3.py (`_session_id_of`, `_revoke`)

## Context
The token response carries no session id, so after a mint the client looks the new
session up in `t3 auth session list --json` by its unique client label. If that list
fails or returns no single match (for example it lags a few seconds behind the mint),
the token is stored with `session_id: null`. On the next re-mint `_revoke` then logs
`t3 token old session not revoked` and leaves the old 30-day full-access session alive.
Nothing retries the lookup and no alert fires.

## Why it matters
A full-access credential outlives its replacement by up to 30 days. It is a loopback
credential in a container, so the risk is low, but the failure is silent.

## Next step
Retry the session lookup once on the next tick that uses the token, or look the id up
again by label right before the revoke, and keep the warning if it is still missing.
