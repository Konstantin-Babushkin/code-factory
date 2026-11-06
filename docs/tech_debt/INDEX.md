# Tech debt index

Known-bad code, missing tests, brittle paths, risky shortcuts. One file per item
in `active/`; move to `resolved/` (don't delete) when fixed, in the same commit
as the fix.

Severity (grep-able `Severity:` field):
- blocker = data corruption, silent partial success, source-of-truth violation,
            paid-API drain risk. Fix before shipping.
- must    = correctness/maintainability hygiene, or deferred work with a named
            trigger.
- nice    = cosmetic, speculative, honor-system.

## Active
- [must] [Stale gsd-core installs on the operator machine](active/2026-11-06-stale-gsd-installs.md)
- [must] [Codex verifier deferred; verify stage uses Claude only](active/2026-11-06-codex-verifier-deferred.md)
- [blocker] [`gsd-tools` on PATH is gsd-sdk, shadows the gsd-core shim](active/2026-11-06-gsd-tools-path-shadow.md)
- [must] [Crashed run with attempts left is never re-dispatched](active/2026-11-06-run-failed-redispatch-gap.md)
- [nice] [Task store crash windows: journal line and reject notes](active/2026-11-06-task-store-crash-windows.md)

## Resolved
- (none yet)
