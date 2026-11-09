---
phase: 02-clients
plan: 07
subsystem: testing
tags: [smoke, t3, telegram, decision-log, docs]
requires:
  - phase: 02-clients
    provides: T3Client and GitClient (02-03, 02-05), TelegramClient (02-04), fakes and contract suite (02-06)
provides:
  - tests/test_smoke_t3.py and tests/test_smoke_telegram.py (4 opt-in smoke tests, marker smoke)
  - make smoke prints probe lines (-rP)
  - L23 decision entry, design v0 and overview updates, CLIENT-02 wording
affects: [03]
tech-stack:
  added: []
  patterns: [docker exec -i + env -i PATH HOME prefix for clients run inside the container, probe lines printed as SMOKE PROBE key=value]
key-files:
  created:
    - tests/test_smoke_t3.py
    - tests/test_smoke_telegram.py
    - docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md
  modified:
    - Makefile
    - docs/architecture/decision_log.md
    - docs/design/v0.md
    - docs/architecture/overview.md
    - docs/tech_debt/INDEX.md
    - docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md
    - docs/tech_debt/active/2026-11-09-stage-events-carry-no-run-id.md
    - .planning/REQUIREMENTS.md
key-decisions:
  - "L23 records P2-D01..P2-D17, the four 2026-11-09 amendments, the L22 ThreadStatus amendment, the SC4 narrowing, no-fetch rebase and the two-argument find_thread"
status: complete
actuals:
  tokens: 7150
  tasks: 3
  commits: 2
---

# Phase 2 Plan 07: Smoke runs and L23 Summary

Opt-in smoke tests that drive the real `t3` 0.1.7 inside the `factory` container through `T3Client` and `GitClient` (`docker exec -i factory env -i PATH HOME`), plus a Telegram send and bad-token pair against the real Bot API, and one L23 entry that logs every Phase 2 decision. The smoke tests are written and collected but have not been run against the real t3 or Telegram (operator skipped Task 3).

## Commits

- f7951f3 test(02-07): add opt-in t3 and telegram smoke runs (Task 1 tracer)
- 42b3812 docs(02-07): log L23 client decisions and document the clients (Task 2)

## What was built

- `tests/test_smoke_t3.py`: `test_thread_lifecycle_in_container` (ensure twice, lookup None, start, poll, assert typed state, `GitClient.clean_up`, `show` again) and `test_start_on_taken_branch_fails_inside_t3` (raw `t3 thread start` on an existing branch, expects exit 0 then FAILED with no branch). Each builds a unique `/tmp/cf-smoke-<id>` repo and removes it and the t3 project in `finally`; cleanup errors are printed, never raised.
- `tests/test_smoke_telegram.py`: send reaches the test chat; bad token error hides the token in `str(error)` and log records. Both skip when `TELEGRAM_BOT_TOKEN` or `CF_SMOKE_TELEGRAM_CHAT_ID` is unset.
- `Makefile`: `smoke` runs `uv run pytest -m smoke -rP`; `verify` untouched.
- L23 in `docs/architecture/decision_log.md` (17 P2-D ids, amendments, L22 amendment, SC4 narrowing, port guardrail, no-fetch rebase, still-unverified list).
- design v0 section 8 T3 client bullet, overview module list, CLIENT-02 now `find_thread(checkout, branch)`.
- Debt: new `2026-11-09-vendor-leak-guard-not-in-verify` (nice, INDEX row); progress notes on `2026-11-09-stage-events-carry-no-run-id` and `2026-11-06-gh-telegram-live-smoke-deferred`.

## Verification

- `make verify`: `858 passed, 4 deselected`; ruff, ruff format, mypy strict, `Contracts: 6 kept, 0 broken.`, marker scan all green.
- `uv run pytest -m smoke --collect-only -q` lists exactly 4 tests; the default run reports `4 deselected`.
- SC3 grep (`threadId|reviewDecision|pendingRequestCount|sendMessage|--body-file` in src outside `clients/`): no output.
- No real token pattern in `tests/` or `src/`.

## Task 3 result

Skipped by the operator. The paid smoke (`make smoke`) was not run, so there are no SMOKE PROBE lines and no pass count. L23 "Still unverified, tracked" lists the probes as still unverified: seconds until `show.branch` is set, title lookup before that, `start` on a taken branch exiting 0 then failing, `show` after worktree removal, and the Telegram send and bad-token error text. The same probes stay tracked in the debt items `2026-11-09-t3-fixtures-partly-derived` and `2026-11-06-gh-telegram-live-smoke-deferred`; the trigger of the fixtures item has not fired. ROADMAP SC5 (live smoke against the real t3) is therefore met only as far as the opt-in tests exist and are collected; the live run is outstanding and the phase verifier should treat it as a known gap, not a pass.

## Deviations from Plan

**1. [Orchestrator override] Tests and implementation in one commit.** The pre-commit hook runs `make verify` and `--no-verify` is forbidden, so no failing-tests-only commit exists. Task 1 is test code only (nothing to turn green); Task 2 is docs.

**2. [Execution mode] No tracer checkpoint.** The operator said no mid-checkpoints. The tracer's `<verify>` (collect-only, deselected check, `make verify`) was run green and Task 2 started directly. The tracer's real end-to-end proof would have been Task 3, which was skipped.

**3. [Plan wording] Throwaway repo built with `git init` plus `remote add`, not `git clone`.** Same result (bare origin, repo with one empty commit on `main` pushed with upstream) without cloning an empty repo whose default branch name depends on git config.

**4. [Acceptance wording] `CLEAN_ENV = ("env", "-i")` constant.** `ruff format` splits a literal `"env", "-i"` across lines, so the constant keeps the plan's grep for `env", "-i"` true.

**5. Local check of the setup script only.** The container shell script was run against a scratch directory on the host to confirm it builds the repo; nothing was run in the container.

**6. [Task 3] Operator chose "skip".** Checkpoint resolved without running the paid smoke, per the plan's skip path.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- tests/test_smoke_t3.py, tests/test_smoke_telegram.py, docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md present (verified before commit).
- Commits f7951f3 and 42b3812 present in git log.
