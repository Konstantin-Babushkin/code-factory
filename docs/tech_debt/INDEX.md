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
- [must] [Live gh and Telegram smoke runs deferred](active/2026-11-06-gh-telegram-live-smoke-deferred.md)
- [nice] [Task store crash windows: journal line and reject notes](active/2026-11-06-task-store-crash-windows.md)
- [must] [`make verify` fails on unformatted Python fences in planning markdown](active/2026-11-07-ruff-formats-planning-markdown.md)
- [nice] [pipeline.py mixes pipeline loading with the L18 rule checks](active/2026-11-09-pipeline-module-mixes-loading-and-rules.md)
- [nice] [Verifier worktrees left behind by a failed cleanup are never retried](active/2026-11-09-verifier-worktree-leftovers-have-no-sweeper.md)
- [must] [`show` reads fixed artifact names](active/2026-11-07-show-fixed-artifact-names.md)
- [must] [Invalid-UTF-8 task.yaml or factory.yaml crashes the store](active/2026-11-09-invalid-utf8-crashes-task-store.md)
- [must] [Pipeline loader accepts forward on_fail and meaningless on_reject](active/2026-11-09-pipeline-checks-accept-forward-targets.md)
- [must] [Phase 1 code review backlog (WR-03, 05..08, 11 and info items)](active/2026-11-09-phase-1-review-backlog.md)
- [must] [t3 start, send and non-idle show fixtures are derived, not recorded](active/2026-11-09-t3-fixtures-partly-derived.md)
- [must] [find_thread scans only the 50 newest threads](active/2026-11-09-find-thread-scan-limit.md)
- [nice] [Detached command run is a process-group leader, not a session leader](active/2026-11-09-detached-spawn-has-no-new-session.md)
- [must] [Claude transcript fixture is derived, not recorded](active/2026-11-09-claude-transcript-fixture-derived.md)
- [nice] [send_turn and poll adoption logs carry no task id or stage](active/2026-11-09-agent-run-logs-lack-task-id.md)
- [nice] [SC3 vendor-leak check is one-time greps, not in make verify](active/2026-11-09-vendor-leak-guard-not-in-verify.md)
- [must] [GitClient `_ref` blocks only a leading dash](active/2026-11-09-git-ref-guard-allows-refspecs.md)
- [must] [Unmerged paths with non-ASCII names come back quoted](active/2026-11-09-git-unmerged-paths-quoted.md)
- [must] [`clean_up` treats broad errors as already gone](active/2026-11-09-git-clean-up-broad-gone-markers.md)
- [must] [One unreadable thread aborts find_thread](active/2026-11-09-find-thread-one-bad-thread-aborts.md)
- [must] [Two client error branches have no test](active/2026-11-09-client-untested-error-branches.md)
- [nice] [ProcessStartError blames the program when cwd is missing](active/2026-11-09-process-start-error-blames-program.md)
- [must] [Process timeout kills only the direct child](active/2026-11-09-process-timeout-kills-only-child.md)
- [must] [Redaction knows only env secrets and exact substrings](active/2026-11-09-redaction-env-only-substring-only.md)
- [nice] [T3 positional arguments are not guarded against a leading dash](active/2026-11-09-t3-positional-args-unguarded.md)
- [must] [Telegram send has no 4096-character cap](active/2026-11-09-telegram-no-length-cap.md)
- [nice] [gh-stub contract cases for open vs closed PR only test the stub](active/2026-11-09-gh-contract-cases-test-the-stub.md)
- [nice] [Telegram bad-token smoke test requires a real token it does not use](active/2026-11-09-telegram-bad-token-smoke-needs-token.md)
- [nice] [continue_rebase flags intended conflict-marker lines in staged files](active/2026-11-09-marker-scan-flags-intended-marker-lines.md)
- [must] [continue_rebase scan and staging cover every path of the replayed commit](active/2026-11-09-continue-rebase-scans-whole-replayed-commit.md)
- [nice] [02-08 tests: tautological fake case, timing-dependent socket helpers, thin Telegram failure log](active/2026-11-09-gap-closure-test-hygiene.md)
- [nice] [The over-budget comparison lives in lifecycle and in health](active/2026-11-09-budget-limit-compare-lives-twice.md)
- [must] [PR body is not updated when a changes-requested round re-publishes](active/2026-11-09-pr-body-not-updated-on-republish.md)
- [must] [A second change request without an approval in between is not detected](active/2026-11-09-pr-second-change-request-undetected.md)
- [must] [Usage-limit detection and global pause are deferred](active/2026-11-09-usage-limit-pause-deferred.md)
- [must] [tick.py mixes rendering, dispatch, reconcile, PR gates and spend in one class](active/2026-11-09-tick-module-mixes-render-dispatch-and-gates.md)
- [nice] [T3 operation names are free-text literals duplicated in MUTATING_OPERATIONS](active/2026-11-09-t3-operation-names-are-free-text.md)
- [nice] [A crash between prompt.md and the intent save leaves an orphan run dir](active/2026-11-09-crash-before-intent-save-orphans-a-run-dir.md)
- [must] [SC7 live conveyor smoke not yet run](active/2026-11-10-sc7-live-conveyor-smoke-deferred.md)

## Resolved
- [must] [Design v0 and workflow.md still describe the old fixed lifecycle](resolved/2026-11-07-design-docs-old-lifecycle.md)
- [blocker] [`gsd-tools` on PATH is gsd-sdk, shadows the gsd-core shim](resolved/2026-11-06-gsd-tools-path-shadow.md)
- [must] [Crashed run with attempts left is never re-dispatched](resolved/2026-11-06-run-failed-redispatch-gap.md)
- [must] [StageDone and RunFailed carry no run id](resolved/2026-11-09-stage-events-carry-no-run-id.md)
- [nice] [A stage that cannot start leaves an empty run dir per tick](resolved/2026-11-09-run-dir-created-before-stage-setup-check.md)
- [must] [AgentIDEOutcomeUnknown has no consumer and covers the idempotent project add](resolved/2026-11-09-t3-outcome-unknown-has-no-consumer.md)
