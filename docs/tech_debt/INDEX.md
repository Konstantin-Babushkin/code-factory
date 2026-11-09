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
- [must] [Crashed run with attempts left is never re-dispatched](active/2026-11-06-run-failed-redispatch-gap.md)
- [must] [Live gh and Telegram smoke runs deferred](active/2026-11-06-gh-telegram-live-smoke-deferred.md)
- [nice] [Task store crash windows: journal line and reject notes](active/2026-11-06-task-store-crash-windows.md)
- [must] [`make verify` fails on unformatted Python fences in planning markdown](active/2026-11-07-ruff-formats-planning-markdown.md)
- [nice] [pipeline.py mixes pipeline loading with the L18 rule checks](active/2026-11-09-pipeline-module-mixes-loading-and-rules.md)
- [must] [`show` reads fixed artifact names](active/2026-11-07-show-fixed-artifact-names.md)
- [must] [Invalid-UTF-8 task.yaml or factory.yaml crashes the store](active/2026-11-09-invalid-utf8-crashes-task-store.md)
- [must] [StageDone and RunFailed carry no run id](active/2026-11-09-stage-events-carry-no-run-id.md)
- [must] [Pipeline loader accepts forward on_fail and meaningless on_reject](active/2026-11-09-pipeline-checks-accept-forward-targets.md)
- [must] [Phase 1 code review backlog (WR-03, 05..08, 11 and info items)](active/2026-11-09-phase-1-review-backlog.md)
- [must] [t3 start, send and non-idle show fixtures are derived, not recorded](active/2026-11-09-t3-fixtures-partly-derived.md)
- [must] [find_thread scans only the 50 newest threads](active/2026-11-09-find-thread-scan-limit.md)
- [nice] [SC3 vendor-leak check is one-time greps, not in make verify](active/2026-11-09-vendor-leak-guard-not-in-verify.md)

## Resolved
- [must] [Design v0 and workflow.md still describe the old fixed lifecycle](resolved/2026-11-07-design-docs-old-lifecycle.md)
- [blocker] [`gsd-tools` on PATH is gsd-sdk, shadows the gsd-core shim](resolved/2026-11-06-gsd-tools-path-shadow.md)
