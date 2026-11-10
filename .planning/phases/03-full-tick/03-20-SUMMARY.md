---
phase: 03-full-tick
plan: 20
subsystem: docs
tags: [decision-log, L25, tech-debt, gap-closure, docs-only]
requires:
  - phase: 03-full-tick
    provides: "plans 03-16..03-19 (classified tick failures, boundary validation, per-provider usage, branch and worktree guard), 03-REVIEW, 03-VERIFICATION"
provides:
  - "decision_log.md L25 (token usage read per agent provider) and dated L24 amendments for CR-01, CR-02, WR-01, WR-03, WR-05, WR-09 and the traceback log key"
  - "docs/design/v0.md, docs/architecture/overview.md and REQUIREMENTS.md TICK-08 aligned with L25"
  - "11 new tech-debt files and 8 Seen-again notes: every unfixed review finding and gap-closure residual lives in a file"
  - "make verify evidence after all four gap plans"
affects: []
actuals:
  tokens: 6600
  tasks: 3
  commits: 3
key-files:
  created:
    - docs/tech_debt/active/2026-11-10-poll-time-side-effects-not-replay-safe.md
    - docs/tech_debt/active/2026-11-10-publish-commits-unverified-leftovers.md
    - docs/tech_debt/active/2026-11-10-command-cancel-signals-reused-pid.md
    - docs/tech_debt/active/2026-11-10-config-numbers-unbounded.md
    - docs/tech_debt/active/2026-11-10-json-log-formatter-drops-extras.md
    - docs/tech_debt/active/2026-11-10-command-atomic-write-duplicates-store-helper.md
    - docs/tech_debt/active/2026-11-10-operator-cancel-and-gate-approve-leave-work-behind.md
    - docs/tech_debt/active/2026-11-10-phase-3-review-dead-bits.md
    - docs/tech_debt/active/2026-11-10-implement-prompt-claude-only.md
    - docs/tech_debt/active/2026-11-10-foreign-transcript-line-refuses-tick.md
    - docs/tech_debt/active/2026-11-10-unclassified-tick-error-not-counted.md
  modified:
    - docs/architecture/decision_log.md
    - docs/design/v0.md
    - docs/architecture/overview.md
    - .planning/REQUIREMENTS.md
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md
key-decisions:
  - "L25 logged with option 1 (usage per provider); option 3 (Claude-only) rejected, option 2 (adapter port) deferred"
  - "03-19 checkpoint answer option-c cited in the L24 publish-order amendment; target.worktree_root not added to the v0 config sample"
  - "SC7 / E2E-02 stays open; no paid run, no requirement marked complete"
requirements-completed: []
duration: 25min
completed: 2026-11-10
status: complete
---

# Phase 03 Plan 20: Decisions logged, debt captured, gate green Summary

L25 (token usage read per agent provider) is in the decision log with dated L24 amendments for the six gap-closure fixes, and every review finding the operator chose not to fix now lives in `docs/tech_debt/active/`.

## Tasks

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | L25, L24 amendments, v0 / overview / TICK-08 follow | c93c83b | decision_log.md, v0.md, overview.md, REQUIREMENTS.md |
| 2 | File every unfixed finding and residual as tech debt | 2c11457 | INDEX.md, 11 new files, 8 existing files |
| 3 | SC7 note and the gate | 4171eb3 | sc7 debt file |

## What changed

- **L25** after L24: context, the three options (per provider chosen; adapter port deferred; Claude-only rejected), the rules plans 03-17 and 03-18 shipped (`ports.UsageSource` per provider, `run_provider`, default provider `claudeAgent` with the ASSUMPTION flagged, cost-unknown behavior, day spend per distinct reader, unpriced model still refuses, zero-token drop), consequences (budgets cannot cap a provider without a reader, PR cost line counts known spend, `implement.md` Claude-only) and the operator decision date 2026-11-10.
- **L24 amendments** (9 `Amended 2026-11-10` lines, each citing plan and review id): Errors (CR-01), Logs / `traceback` key, Feedback and answers / `SetupFailed` (WR-03), Budget rules / poll first (WR-01), Cost (CR-02, L25), verifier `prepare` refusals (WR-03) and `goal_met` (WR-09), the D-12 publish order with the 03-19 option-c branch and worktree guard (WR-05), and a pointer in D-11 merge cleanup.
- **Design docs**: v0 §7 tick sketch (usage per provider, poll-first budget, stage that cannot start counts an attempt), §9 `prices` comment, §11 failure handling, module tree (`usage.py`, `stages/branches.py`); overview gets `usage` and `stages/branches` lines and the reader line. `target.worktree_root` NOT added (option-c answered at 03-19). TICK-08 got the `Amended (L25)` sentence; no requirement checkbox or traceability row was touched.
- **Debt**: 11 new Severity must files with INDEX rows (WR-02, WR-06, WR-07, WR-12, IN-01, IN-03, IN-04, IN-05, implement prompt Claude-only, malformed foreign transcript line, unclassified tick error). `Seen again 2026-11-10` notes in 8 existing files (invalid-utf8 WR-04, find-thread scan limit and one-bad-thread WR-08, show-fixed-artifact-names WR-10, git-unmerged-paths-quoted and marker-scan WR-11, redaction IN-02, crash-orphan run dir IN-06). Two existing files were raised from nice to must (marker-scan, crash-orphan) so every unfixed finding is Severity must as the plan states; INDEX rows updated in the same commit.
- **SC7**: the debt file's Next step notes CR-02 and WR-05 are fixed so `make smoke` can run; the paid run stays the operator's. `make smoke` was not run; 03-UAT.md untouched.
- The 03-19 note about `test_push_of_an_unknown_branch_is_a_plain_git_error` (now trips the HEAD check, assertion unchanged) does not change documented behavior, so it is not repeated in the log or a debt note.

## Verification

Command: `make verify`, run from the repo root after all four gap plans and Tasks 1-3 landed.

- ruff check: All checks passed; ruff format: 272 files already formatted
- mypy strict: `Success: no issues found in 84 source files`
- import-linter: `Contracts: 9 kept, 0 broken.` (every contract line `KEPT`)
- pytest: `1628 passed, 5 deselected in 105.97s (0:01:45)`
- exit code: 0

All three task commits also passed the pre-commit hook running `make verify`.

## Deviations from Plan

None - plan executed exactly as written. Judgement calls, not deviations: severity of the two existing files raised to must (see above); the "Seen again" note for marker-scan states the raise.

## Debt / ideas filed

Yes. Paths (all under `docs/tech_debt/active/`, INDEX rows added):

- `2026-11-10-poll-time-side-effects-not-replay-safe.md`
- `2026-11-10-publish-commits-unverified-leftovers.md`
- `2026-11-10-command-cancel-signals-reused-pid.md`
- `2026-11-10-config-numbers-unbounded.md`
- `2026-11-10-json-log-formatter-drops-extras.md`
- `2026-11-10-command-atomic-write-duplicates-store-helper.md`
- `2026-11-10-operator-cancel-and-gate-approve-leave-work-behind.md`
- `2026-11-10-phase-3-review-dead-bits.md`
- `2026-11-10-implement-prompt-claude-only.md`
- `2026-11-10-foreign-transcript-line-refuses-tick.md`
- `2026-11-10-unclassified-tick-error-not-counted.md`

Notes added to the 8 existing files listed above. No ideas filed.

## Open for the operator

- SC7 / E2E-02: the paid `make smoke` run and 03-UAT.md tests 1-7 (debt `2026-11-10-sc7-live-conveyor-smoke-deferred`).
- Decision: refuse or skip-and-count a malformed foreign transcript line (debt `2026-11-10-foreign-transcript-line-refuses-tick`).
- ASSUMPTION in L25: the container's T3 project default is Claude, so a missing `t3:` block is priced with the `claudeAgent` reader.

## Known Stubs

None.

## Threat Flags

None. Documentation only; no token, chat id or secret value in any new text (T-03-20-01). Every unfixed finding has a file or a dated note plus an INDEX row (T-03-20-02).

## Self-Check: PASSED

- FOUND: `## L25` in docs/architecture/decision_log.md; 9 `Amended 2026-11-10` lines; CR-01, CR-02, WR-01, WR-03, WR-05, WR-09 all present; `L25` in REQUIREMENTS.md and v0.md.
- FOUND: 12 files `docs/tech_debt/active/2026-11-10-*.md`, all `Severity: must`, all with INDEX rows; 8 files with `Seen again 2026-11-10`.
- FOUND commits: c93c83b, 2c11457, 4171eb3.
