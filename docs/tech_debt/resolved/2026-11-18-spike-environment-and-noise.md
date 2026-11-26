# Spike environment failure and daemon log noise

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: manager spike on a throwaway repo against the real T3 desktop app
Related files:
- src/code_factory/process.py (runs `python -m code_factory.jobguard`)
- src/code_factory/cli.py:903 (`NoNotifier("alerts not configured")`) and src/code_factory/alerts.py
- src/code_factory/clients/git.py:493 (`git state already gone`)

## Context
The spike met one environment failure and three noisy but harmless behaviours.
- The host failed to mint a pairing code on the desktop app (environment, not the feature). After that every tick logs `thread status update failed` and the watchdog reports `t3_token` every minute.
- Every daemon job prints `RuntimeWarning: 'code_factory.jobguard' found in sys.modules`, because `process.py` runs `python -m code_factory.jobguard` while the package already imported it.
- With `alerts: null` the watchdog logs `alerts not configured` at error level for every finding.
- Releasing a manager branch that was never pushed tries a remote delete and logs `git state already gone`.

## Why it matters
Real errors drown in repeated lines and the operator learns to ignore the log; the pairing failure is the only one with a real effect, and it is fixed on the host.

## Next step
Run the job guard without importing it first (or filter the warning), log `alerts not configured` once at warning level, skip the remote delete for a branch that was never pushed.
