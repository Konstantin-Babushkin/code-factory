# Tech debt index

Known-bad code, missing tests, brittle paths, risky shortcuts. One file per item
in `active/`; move to `resolved/` (don't delete) when fixed, in the same commit
as the fix. An item not worth fixing, or merged into another, moves to `resolved/`
too with `Status: wontfix` and a `Closed:` reason (L32); its row is tagged `[wontfix]`.

Severity (grep-able `Severity:` field):
- blocker = data corruption, silent partial success, source-of-truth violation,
            paid-API drain risk. Fix before shipping.
- must    = correctness/maintainability hygiene, or deferred work with a named
            trigger.
- nice    = cosmetic, speculative, honor-system.

Effort (grep-able `Effort:` field, set by the filing agent; the debt feeder ranks on it):
- low  = one focused change finishable in one run: a few files, existing
         patterns, no new decision, no operator action.
- high = anything else: a design choice or decision-log entry, several modules,
         infra or the container, an external account or an operator step.

## Active
- [must] [Codex verifier deferred; verify stage uses Claude only](active/2026-11-06-codex-verifier-deferred.md)
- [must] [Live gh and Telegram smoke runs deferred](active/2026-11-06-gh-telegram-live-smoke-deferred.md)
- [nice] [Task store crash windows: journal line and reject notes](active/2026-11-06-task-store-crash-windows.md)
- [must] [`make verify` fails on unformatted Python fences in planning markdown](active/2026-11-07-ruff-formats-planning-markdown.md)
- [nice] [pipeline.py mixes pipeline loading with the L18 rule checks](active/2026-11-09-pipeline-module-mixes-loading-and-rules.md)
- [nice] [Verifier worktrees left behind by a failed cleanup are never retried](active/2026-11-09-verifier-worktree-leftovers-have-no-sweeper.md)
- [must] [`show` reads fixed artifact names](active/2026-11-07-show-fixed-artifact-names.md)
- [must] [Phase 1 code review backlog (WR-03, 07, 08, 11 and info items)](active/2026-11-09-phase-1-review-backlog.md)
- [must] [t3 start, send and non-idle show fixtures are derived, not recorded](active/2026-11-09-t3-fixtures-partly-derived.md)
- [must] [find_thread scans only the 50 newest threads](active/2026-11-09-find-thread-scan-limit.md)
- [must] [Claude transcript fixture is derived, not recorded](active/2026-11-09-claude-transcript-fixture-derived.md)
- [nice] [send_turn and poll adoption logs carry no task id or stage](active/2026-11-09-agent-run-logs-lack-task-id.md)
- [nice] [SC3 vendor-leak check is one-time greps, not in make verify](active/2026-11-09-vendor-leak-guard-not-in-verify.md)
- [nice] [ProcessStartError blames the program when cwd is missing](active/2026-11-09-process-start-error-blames-program.md)
- [must] [Redaction knows only env secrets and exact substrings](active/2026-11-09-redaction-env-only-substring-only.md)
- [nice] [02-08 tests: tautological fake case, timing-dependent socket helpers, thin Telegram failure log](active/2026-11-09-gap-closure-test-hygiene.md)
- [nice] [The over-budget comparison lives in lifecycle and in health](active/2026-11-09-budget-limit-compare-lives-twice.md)
- [must] [PR body is not updated when a changes-requested round re-publishes](active/2026-11-09-pr-body-not-updated-on-republish.md)
- [must] [A second change request without an approval in between is not detected](active/2026-11-09-pr-second-change-request-undetected.md)
- [must] [Usage-limit detection and global pause are deferred](active/2026-11-09-usage-limit-pause-deferred.md)
- [must] [tick.py mixes rendering, dispatch, reconcile, PR gates and spend in one class](active/2026-11-09-tick-module-mixes-render-dispatch-and-gates.md)
- [nice] [T3 operation names are free-text literals duplicated in MUTATING_OPERATIONS](active/2026-11-09-t3-operation-names-are-free-text.md)
- [must] [A crash between prompt.md and the intent save leaves an orphan run dir](active/2026-11-09-crash-before-intent-save-orphans-a-run-dir.md)
- [must] [Rebase settle and poll-time sends are not replay-safe](active/2026-11-10-poll-time-side-effects-not-replay-safe.md)
- [must] [Publish commits unverified leftovers and steers spec and plan files into the PR](active/2026-11-10-publish-commits-unverified-leftovers.md)
- [must] [Operator cancel and PR-gate approve leave processes and worktrees](active/2026-11-10-operator-cancel-and-gate-approve-leave-work-behind.md)
- [must] [A malformed foreign transcript line refuses every tick](active/2026-11-10-foreign-transcript-line-refuses-tick.md)
- [must] [An unclassified exception in a tick step is logged but never counted](active/2026-11-10-unclassified-tick-error-not-counted.md)
- [must] [The implement stage skips /gsd-quick when the target has no ROADMAP.md](active/2026-11-10-gsd-quick-needs-target-roadmap.md)
- [must] [An invalid factory.yaml silences alerts](active/2026-11-10-invalid-config-silences-alerts.md)
- [must] [A dead daemon is not detected or restarted inside the container](active/2026-11-10-daemon-death-undetected.md)
- [nice] [workflow.md diagrams show tick sending alerts and an external scheduler](active/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md)
- [must] [`make factory.daemon` discards daemon logs, and `init` writes empty prices](active/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md)
- [must] [Alert text carries agent-written text to Telegram unredacted](active/2026-11-11-alert-text-is-unredacted-agent-output.md)
- [must] [The debt feeder keeps feeding after debt tasks fail](active/2026-11-11-debt-feeder-has-no-failure-brake.md)
- [nice] [Comments and a test name claim token isolation that only holds for environment variables](active/2026-11-11-token-isolation-claims-overstate-scoping.md)
- [must] [`make smoke` replaces the pinned runner in a running container](active/2026-11-11-smoke-replaces-pinned-runner.md)
- [must] [PR body has no length cap](active/2026-11-11-pr-body-has-no-length-cap.md)
- [must] [Verifier and acceptance session threads are never archived](active/2026-11-12-session-threads-not-archived.md)
- [must] [An old T3 MCP token session can stay valid after a re-mint](active/2026-11-12-t3-old-token-session-not-revoked.md)
- [nice] [test_kill_group_stops_the_child_and_its_forked_helper can raise ProcessLookupError](active/2026-11-12-kill-group-test-races-on-proc-read.md)
- [must] [Host update retries a failing origin sha on every timer run](active/2026-11-13-update-retries-a-failing-sha-every-run.md)
- [must] [discuss and plan prompts point the spec file at the wrong directory](active/2026-11-13-spec-and-plan-file-location-unstated.md)

## Resolved
- [must] [Phase 3 review dead and inconsistent bits](resolved/2026-11-10-phase-3-review-dead-bits.md)
- [must] [Stale gsd-core installs on the operator machine](resolved/2026-11-06-stale-gsd-installs.md)
- [must] [A settle is replaced when the next stage dispatches in the same tick](resolved/2026-11-12-settle-lost-when-next-stage-starts-in-the-same-tick.md)
- [wontfix] [nice] [Debt feeder reads every untaken backlog item on each idle tick](resolved/2026-11-10-feeder-reads-every-item-each-idle-tick.md)
- [wontfix] [nice] [Detached command run is a process-group leader, not a session leader](resolved/2026-11-09-detached-spawn-has-no-new-session.md)
- [wontfix] [nice] [T3 positional arguments are not guarded against a leading dash](resolved/2026-11-09-t3-positional-args-unguarded.md)
- [wontfix] [nice] [gh-stub contract cases for open vs closed PR only test the stub](resolved/2026-11-09-gh-contract-cases-test-the-stub.md)
- [wontfix] [nice] [Telegram bad-token smoke test requires a real token it does not use](resolved/2026-11-09-telegram-bad-token-smoke-needs-token.md)
- [wontfix] [must] [implement.md runs /gsd-quick, which only Claude can run](resolved/2026-11-10-implement-prompt-claude-only.md)
- [must] [factory.yaml numbers have no bounds](resolved/2026-11-10-config-numbers-unbounded.md)
- [must] [Process timeout kills only the direct child](resolved/2026-11-09-process-timeout-kills-only-child.md)
- [must] [Pipeline loader accepts forward on_fail and meaningless on_reject](resolved/2026-11-09-pipeline-checks-accept-forward-targets.md)
- [must] [Invalid-UTF-8 task.yaml or factory.yaml crashes the store](resolved/2026-11-09-invalid-utf8-crashes-task-store.md)
- [must] [Command cancel can signal a reused pid](resolved/2026-11-10-command-cancel-signals-reused-pid.md)
- [must] [Command executor's atomic write duplicates the store helper without fsync](resolved/2026-11-10-command-atomic-write-duplicates-store-helper.md)
- [must] [`clean_up` treats broad errors as already gone](resolved/2026-11-09-git-clean-up-broad-gone-markers.md)
- [must] [continue_rebase flags intended conflict-marker lines in staged files](resolved/2026-11-09-marker-scan-flags-intended-marker-lines.md)
- [must] [GitClient `_ref` blocks only a leading dash](resolved/2026-11-09-git-ref-guard-allows-refspecs.md)
- [must] [One unreadable thread aborts find_thread](resolved/2026-11-09-find-thread-one-bad-thread-aborts.md)
- [must] [Unmerged paths with non-ASCII names come back quoted](resolved/2026-11-09-git-unmerged-paths-quoted.md)
- [must] [continue_rebase scan and staging cover every path of the replayed commit](resolved/2026-11-09-continue-rebase-scans-whole-replayed-commit.md)
- [must] [Two client error branches have no test](resolved/2026-11-09-client-untested-error-branches.md)
- [must] [Telegram send has no 4096-character cap](resolved/2026-11-09-telegram-no-length-cap.md)
- [must] [SC7 live conveyor smoke not yet run](resolved/2026-11-10-sc7-live-conveyor-smoke-deferred.md)
- [must] [Design v0 and workflow.md still describe the old fixed lifecycle](resolved/2026-11-07-design-docs-old-lifecycle.md)
- [blocker] [`gsd-tools` on PATH is gsd-sdk, shadows the gsd-core shim](resolved/2026-11-06-gsd-tools-path-shadow.md)
- [must] [Crashed run with attempts left is never re-dispatched](resolved/2026-11-06-run-failed-redispatch-gap.md)
- [must] [StageDone and RunFailed carry no run id](resolved/2026-11-09-stage-events-carry-no-run-id.md)
- [nice] [A stage that cannot start leaves an empty run dir per tick](resolved/2026-11-09-run-dir-created-before-stage-setup-check.md)
- [must] [AgentIDEOutcomeUnknown has no consumer and covers the idempotent project add](resolved/2026-11-09-t3-outcome-unknown-has-no-consumer.md)
- [must] [JSON log formatter drops extras outside LOG_FIELDS](resolved/2026-11-10-json-log-formatter-drops-extras.md)
