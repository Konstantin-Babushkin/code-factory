---
phase: 05-dogfood
plan: 06
subsystem: dogfood
tags: [tech-debt-labels, dogfood-protocol, decision-log]
status: partial
requires:
  - phase: 05-dogfood
    provides: 05-01..05-05 (pinned runner, acceptance_run, stage names, journal facts, stats, export)
provides:
  - tests/test_tech_debt_labels.py strict Severity and Effort gate in make verify
  - Effort rubric in TEMPLATE.md and INDEX.md, filing-agent rule in AGENTS.md
  - Effort label on every active debt item
  - docs/guides/dogfood.md operator protocol
  - L28 group "Dogfood protocol (D-04..D-07, D-18)"
affects: [05-06 Task 3 operator run, 05-06 Task 4 result record]
key-files:
  created:
    - tests/test_tech_debt_labels.py
    - docs/guides/dogfood.md
  modified:
    - AGENTS.md
    - docs/tech_debt/TEMPLATE.md
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/active/*.md
    - docs/HOW_TO_DEVELOP.md
    - docs/architecture/decision_log.md
requirements: [DOG-02, DOG-03]
---

# Phase 5 Plan 06: Dogfood protocol and debt labels (partial) Summary

Strict agent-set debt-label gate plus the operator dogfood protocol are done; the run itself is waiting for the operator.

## Status

| Task | State | Commit |
| ---- | ----- | ------ |
| 1 Tracer: label gate, rubric, AGENTS rule, Effort backfill | complete | 1834b24 |
| 2 Dogfood guide, HOW_TO_DEVELOP link, L28 protocol group | complete | 8c3ebef |
| 3 Operator dogfood run (checkpoint:human-verify, blocking) | awaiting operator | none |
| 4 Record result in L28 and ROADMAP spike row, file chosen debt | pending (needs the Task 3 reply) | none |

Plan 05-06 is NOT complete. ROADMAP and STATE were not advanced for it.

## Task 1: label gate and backfill

- Red first: `uv run pytest tests/test_tech_debt_labels.py -q` failed listing 53 items without `Effort:` (1 failed, 7 passed). After the backfill it passes (8 passed).
- Tracer feedback gate: self-approved after the automated verify passed (operator instruction: no intermediate human gates).
- `src/code_factory/debt_feeder.py` is untouched; `git show --name-only --format= HEAD -- src/code_factory/debt_feeder.py` prints nothing.
- The task commit adds exactly one line and deletes none in each backfilled file (`git show --numstat` awk check printed nothing).
- `make verify` before commit: `2152 passed, 6 deselected in 238.51s`, EXIT=0. The pre-commit hook `make verify` also reported Passed on the final commit.

Counts: 52 files backfilled, 25 `low`, 27 `high`. Eight items already had a valid `Effort:` and kept it (daemon-death-undetected high, workflow-diagrams-show-tick-sending-alerts low, alert-text-is-unredacted-agent-output low, debt-feeder-has-no-failure-brake low, factory-image-lacks-code-factory-and-daemon-logs low, pr-body-has-no-length-cap low, smoke-replaces-pinned-runner high, token-isolation-claims-overstate-scoping low). Active totals now: 31 low, 29 high (60 files).

Rubric used (TEMPLATE.md): low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step.

| File | Severity | Effort |
| ---- | -------- | ------ |
| 2026-11-06-codex-verifier-deferred | must | high |
| 2026-11-06-gh-telegram-live-smoke-deferred | must | high |
| 2026-11-06-stale-gsd-installs | must | high |
| 2026-11-06-task-store-crash-windows | nice | high |
| 2026-11-07-ruff-formats-planning-markdown | must | high |
| 2026-11-07-show-fixed-artifact-names | must | high |
| 2026-11-09-agent-run-logs-lack-task-id | nice | low |
| 2026-11-09-budget-limit-compare-lives-twice | nice | low |
| 2026-11-09-claude-transcript-fixture-derived | must | high |
| 2026-11-09-client-untested-error-branches | must | low |
| 2026-11-09-continue-rebase-scans-whole-replayed-commit | must | low |
| 2026-11-09-crash-before-intent-save-orphans-a-run-dir | must | high |
| 2026-11-09-detached-spawn-has-no-new-session | nice | high |
| 2026-11-09-find-thread-one-bad-thread-aborts | must | low |
| 2026-11-09-find-thread-scan-limit | must | high |
| 2026-11-09-gap-closure-test-hygiene | nice | low |
| 2026-11-09-gh-contract-cases-test-the-stub | nice | high |
| 2026-11-09-git-clean-up-broad-gone-markers | must | low |
| 2026-11-09-git-ref-guard-allows-refspecs | must | low |
| 2026-11-09-git-unmerged-paths-quoted | must | low |
| 2026-11-09-invalid-utf8-crashes-task-store | must | low |
| 2026-11-09-marker-scan-flags-intended-marker-lines | must | low |
| 2026-11-09-phase-1-review-backlog | must | high |
| 2026-11-09-pipeline-checks-accept-forward-targets | must | low |
| 2026-11-09-pipeline-module-mixes-loading-and-rules | nice | low |
| 2026-11-09-pr-body-not-updated-on-republish | must | high |
| 2026-11-09-pr-second-change-request-undetected | must | high |
| 2026-11-09-process-start-error-blames-program | nice | low |
| 2026-11-09-process-timeout-kills-only-child | must | low |
| 2026-11-09-redaction-env-only-substring-only | must | high |
| 2026-11-09-t3-fixtures-partly-derived | must | high |
| 2026-11-09-t3-operation-names-are-free-text | nice | low |
| 2026-11-09-t3-positional-args-unguarded | nice | low |
| 2026-11-09-telegram-bad-token-smoke-needs-token | nice | low |
| 2026-11-09-tick-module-mixes-render-dispatch-and-gates | must | high |
| 2026-11-09-usage-limit-pause-deferred | must | high |
| 2026-11-09-vendor-leak-guard-not-in-verify | nice | low |
| 2026-11-09-verifier-worktree-leftovers-have-no-sweeper | nice | high |
| 2026-11-10-command-atomic-write-duplicates-store-helper | must | low |
| 2026-11-10-command-cancel-signals-reused-pid | must | low |
| 2026-11-10-config-numbers-unbounded | must | low |
| 2026-11-10-feeder-reads-every-item-each-idle-tick | nice | low |
| 2026-11-10-foreign-transcript-line-refuses-tick | must | high |
| 2026-11-10-gsd-quick-needs-target-roadmap | must | high |
| 2026-11-10-implement-prompt-claude-only | must | high |
| 2026-11-10-invalid-config-silences-alerts | must | high |
| 2026-11-10-json-log-formatter-drops-extras | must | low |
| 2026-11-10-operator-cancel-and-gate-approve-leave-work-behind | must | high |
| 2026-11-10-phase-3-review-dead-bits | must | low |
| 2026-11-10-poll-time-side-effects-not-replay-safe | must | high |
| 2026-11-10-publish-commits-unverified-leftovers | must | high |
| 2026-11-10-unclassified-tick-error-not-counted | must | high |

Review note for the operator: borderline calls were settled toward `high` when the item's own next step offers options or needs an operator decision, and toward `low` when the next step names one fix in one module. Items to glance at: `pipeline-module-mixes-loading-and-rules` (low, a 200-line move), `command-cancel-signals-reused-pid` (low), `phase-3-review-dead-bits` (low, three small changes), `crash-before-intent-save-orphans-a-run-dir` (high, options). With `prefer: effort` these decide feeding order.

## Task 2: dogfood guide and L28 group

Detection results (run at Task 2 time, on this branch which holds 05-01..05-05):

| Command | Result | Piece |
| ------- | ------ | ----- |
| `grep -n "class FailureKind" src/code_factory/models.py` | line 322 | journal facts shipped |
| `uv run code-factory stats --help` | exit 0 | stats shipped |
| `grep -n "class StatsConfig" src/code_factory/models.py` | line 206 | recurring flag shipped |
| `uv run code-factory export --help` | exit 0 | export shipped |

The guide is therefore written for the full state, with its line `Measurement pieces in this run: journal facts shipped, stats shipped, recurring flag shipped, export shipped`, the `stats: {flag_after: 3}` block and the `code-factory export` step. No cut branch applies. The operator must re-run the four detection commands against the actual `origin/main` sha if anything was cut when the plans are merged; the guide's line must match.

Task 2 acceptance greps all passed: the eight required sections, `make factory.build REF=`, `prefer: effort`, `templates/`, `make smoke`, `code-factory status`, the `Measurement pieces in this run:` line, `flag_after: 3`, `code-factory export`, one `dogfood.md` line in HOW_TO_DEVELOP.md, and D-04, D-05, D-06, D-07, D-18 inside L28. The pre-commit `make verify` reported Passed on the Task 2 commit.

## Deviations from Plan

**1. [Process] The first Task 1 commit attempt failed in the hook with "files were modified by this hook".** I edited Task 2 files while the hook's `make verify` ran. Nothing was lost; the retry on an untouched tree passed. No code change.

Otherwise none. Plan executed as written for Tasks 1 and 2.

## Unverified

- The guide's container commands (`init`, `docker compose ... exec`, image label inspect, `daemon started` in `docker logs`) were written from `factory-container.md`, v0 section 9/10 and the CLI parsers; none was run (no Docker, no factory, by instruction). The first real use is Task 3.
- The `init` argument form with the GitHub https URL is from the CLI help text; whether the container checkout path needs a pre-existing clone is not confirmed.
- Whether the interim verifier model id and prices resolve is left to the operator's factory.yaml.
- `make smoke`, live T3, GitHub, Telegram and paid-API behavior: not exercised.
- Debt `2026-11-11-factory-image-lacks-code-factory-and-daemon-logs` is still in the active list; the guide assumes 05-01 made the image carry the runner (L28 D-01). Check with `docker image inspect` in the guide's step 3 and `code-factory` in the container.

## Known Stubs

None.

## Awaiting operator (Task 3)

Blocking checkpoint (`gate="blocking-human"` semantics, no auto-approval). Precondition: Tasks 1 and 2 and plans 05-01..05-05 are merged to `main` and pushed, `make verify` green on `origin/main`. Then follow `docs/guides/dogfood.md`, collect the record and reply (see the checkpoint message). Task 4 starts from that reply.

## Self-Check: PASSED

- FOUND: tests/test_tech_debt_labels.py, docs/guides/dogfood.md
- FOUND commits: 1834b24, 8c3ebef
