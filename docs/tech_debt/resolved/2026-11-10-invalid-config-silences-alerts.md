# An invalid factory.yaml silences alerts

Severity: must
Effort: high
Status: resolved
Resolved in: T-0044 commit "fix(watchdog): alert the saved destination when factory.yaml is invalid"
Date: 2026-11-10
Source: plan 04-01 (watchdog alerts)
Related files:
- src/code_factory/cli.py (`default_watchdog_collaborators`)
- src/code_factory/watchdog.py (`Watchdog.run` loads the config first)

## Context
`alerts.destination` lives in factory.yaml. A factory.yaml that fails to load stops tick and the watchdog together, so nothing can alert. The daemon log shows the nonzero exits.

## Why it matters
The operator hears nothing exactly when the store is misconfigured.

## Next step
Revisit with HB-01 or when an invalid config first goes unnoticed.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
