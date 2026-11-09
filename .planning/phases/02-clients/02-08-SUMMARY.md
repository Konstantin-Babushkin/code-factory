---
phase: 02-clients
plan: 08
subsystem: clients
tags: [telegram, t3, git, redaction, error-classification, tech-debt, gap-closure]
requires:
  - phase: 02-clients
    provides: TelegramClient (02-04), T3Client and GitClient (02-03, 02-05), contract suite (02-06), L23 (02-07)
provides:
  - Telegram send: every failure is a redacted NotifierError raised from None (CR-01 closed)
  - AgentIDEOutcomeUnknown port error for timeouts on project add, thread start and thread send (WR-05)
  - continue_rebase refuses staged conflict markers and stages exactly what it scanned (WR-03)
  - 13 tech-debt items for the findings not fixed here
affects: [03]
tech-stack:
  added: []
  patterns: [catch (OSError, HTTPException, ValueError) at the client edge and name only the exception class, mutating-vs-read timeout classification]
key-files:
  created:
    - docs/tech_debt/active/2026-11-09-git-ref-guard-allows-refspecs.md
    - docs/tech_debt/active/2026-11-09-git-unmerged-paths-quoted.md
    - docs/tech_debt/active/2026-11-09-git-clean-up-broad-gone-markers.md
    - docs/tech_debt/active/2026-11-09-find-thread-one-bad-thread-aborts.md
    - docs/tech_debt/active/2026-11-09-client-untested-error-branches.md
    - docs/tech_debt/active/2026-11-09-process-start-error-blames-program.md
    - docs/tech_debt/active/2026-11-09-process-timeout-kills-only-child.md
    - docs/tech_debt/active/2026-11-09-redaction-env-only-substring-only.md
    - docs/tech_debt/active/2026-11-09-t3-positional-args-unguarded.md
    - docs/tech_debt/active/2026-11-09-telegram-no-length-cap.md
    - docs/tech_debt/active/2026-11-09-gh-contract-cases-test-the-stub.md
    - docs/tech_debt/active/2026-11-09-telegram-bad-token-smoke-needs-token.md
    - docs/tech_debt/active/2026-11-09-marker-scan-flags-intended-marker-lines.md
  modified:
    - src/code_factory/clients/telegram.py
    - src/code_factory/clients/t3.py
    - src/code_factory/clients/git.py
    - src/code_factory/ports.py
    - tests/http_stub.py
    - tests/test_telegram_client.py
    - tests/test_t3_client.py
    - tests/test_ports_contract.py
    - tests/test_git_client.py
    - docs/architecture/decision_log.md
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Telegram transport/request-construction failures name only the exception class, because their text holds the token repr-escaped and substring redaction cannot match it"
  - "Timeouts on project add, thread start and thread send are AgentIDEOutcomeUnknown (not an AgentIDEUnavailable); the caller checks find_thread or show().latest_run_id before repeating"
  - "continue_rebase scans unmerged plus staged non-deleted files and stages exactly those"
status: complete
actuals:
  tokens: 7450
  tasks: 3
  commits: 4
---

# Phase 2 Plan 08: Telegram token leak, T3 timeout outcome, staged-marker guard Summary

Closes the single Phase 2 verification gap (CR-01: Telegram token leaking through uncaught exceptions), fixes the two review warnings Phase 3 would build on (WR-05 mutating T3 timeouts, WR-03 staged conflict markers), and files the remaining review findings as 13 tech-debt items.

## Commits

- 3a8b61c fix(02-08): keep the telegram token out of every send error (Task 1, tracer)
- ca8bb8b fix(02-08): report t3 mutating-call timeouts as outcome unknown (Task 2)
- c2396f9 fix(02-08): refuse continue_rebase on staged conflict markers (Task 3 Part A)
- 8788ab1 docs(02-08): file deferred phase 2 review findings as tech debt (Task 3 Part B)

## Verification

- `make verify`: `881 passed, 4 deselected` (green at each of the four commits; the pre-commit hook runs it)
- `uv run lint-imports`: `Contracts: 6 kept, 0 broken.`
- Plan Task 3 debt loop (13 files exist, `Severity: must|nice`, `Revisit when`, exactly one INDEX row each) exits 0; no fenced code blocks in the new files.

## What was built

**Task 1 (CR-01).** `from_environ` strips the token (whitespace-only is reported as `TELEGRAM_BOT_TOKEN is not set`) and takes a `base_url`. `send` builds the `Request` inside the `try`; a single `except (OSError, HTTPException, ValueError)` raises `NotifierError("telegram request failed: <ExceptionClass>")` from None through `_failure`. `_http_failure` tolerates the same exceptions when reading an error body. New `tests/http_stub.serve_raw` serves raw bytes with an optional TCP reset. Tests cover newline/space/NUL/embedded-newline tokens, bad base_url, truncated body, reset mid-body, HTTP error with truncated body and connect timeout; none leak any token fragment in `str`, `repr` or log records.

**Task 2 (WR-05).** New `AgentIDEOutcomeUnknown(AgentIDEError)`, deliberately not a subclass of `AgentIDEUnavailable`. `T3Client._run` maps `ProcessTimeoutError` via `_timeout_failure`: operations in `MUTATING_OPERATIONS` become outcome-unknown (log `t3 call outcome unknown`, `result=<operation>`); `thread list` / `thread show` timeouts, missing binary and server-down stay `AgentIDEUnavailable`. The contract suite proves fake and real client agree for a timed-out `thread send`.

**Task 3 (WR-03).** `continue_rebase` checks conflict markers over `sorted(unmerged | staged non-deleted)` (new `_staged`, `diff --cached --name-only -z --diff-filter=d`) and runs `add -A -- <those files>` so the commit holds exactly the scanned worktree content. Five new tests (staged markers, stale index, all staged, empty staged resolution, replayed commit that deletes another file).

## Decision log

Three L23 amendments (Telegram CR-01, T3 client WR-05, Git client WR-03) in `docs/architecture/decision_log.md`.

## Deviations from Plan

### Process deviations

**1. [Process] Tests and implementation committed together**
- The pre-commit hook runs `make verify`, so a RED-only commit cannot land. Per the plan and operator instruction, each task wrote tests first and ran them red locally (Task 1: 10 failures for the expected reasons; Task 2: collection ImportError on the missing class; Task 3: the two expected failures), then landed tests and implementation in one commit.

### Auto-fixed issues

None. The connect-timeout test (`test_send_reports_a_connect_timeout`, relies on Linux dropping SYNs on a full accept queue) passed on its first run and in each of the four `make verify` runs, so it was kept and not filed as debt.

### Minor notes

- `ruff format` reflowed a few lines in the new tests; no behavior change.
- The plan's debt wording "Revisit at ..." was normalised to "Revisit when ..." in three files so the plan's own verify loop matches.
- WR-04 (`git-clean-up-broad-gone-markers.md`) is filed as `Severity: must` with a hard trigger (fix before `clean_up` gets its first runtime caller). The file states plainly that this was downgraded from blocker on operator instruction, because the finding matches the INDEX blocker definition (silent partial success).

## Tech debt filed (all in `/home/kb/Documents/workspace/mad_devs/code-factory/docs/tech_debt/active/`, indexed in `docs/tech_debt/INDEX.md`)

| Severity | File | Finding |
|----------|------|---------|
| must | 2026-11-09-git-ref-guard-allows-refspecs.md | WR-01 |
| must | 2026-11-09-git-unmerged-paths-quoted.md | WR-02 |
| must | 2026-11-09-git-clean-up-broad-gone-markers.md | WR-04 (downgraded from blocker, hard trigger) |
| must | 2026-11-09-find-thread-one-bad-thread-aborts.md | WR-06 |
| must | 2026-11-09-client-untested-error-branches.md | WR-07 remainder |
| nice | 2026-11-09-process-start-error-blames-program.md | IN-01 |
| must | 2026-11-09-process-timeout-kills-only-child.md | IN-02 |
| must | 2026-11-09-redaction-env-only-substring-only.md | IN-03 |
| nice | 2026-11-09-t3-positional-args-unguarded.md | IN-04 |
| must | 2026-11-09-telegram-no-length-cap.md | IN-05 |
| nice | 2026-11-09-gh-contract-cases-test-the-stub.md | IN-06 |
| nice | 2026-11-09-telegram-bad-token-smoke-needs-token.md | IN-07 |
| nice | 2026-11-09-marker-scan-flags-intended-marker-lines.md | new, from the WR-03 fix |

## Known Stubs

None.

## Threat Flags

None. No new network endpoint, auth path or trust-boundary file access beyond the plan's threat model (T-02-80..T-02-86).

## Open human verification

The 02-07 paid live smoke (`make smoke` against real t3 and the real Telegram Bot API) is still an open human verification item; this plan did not run it.

## Requirements

Plan frontmatter lists SEC-01, CLIENT-01, CLIENT-02, CLIENT-04, CLIENT-05; see the state update notes in the orchestrator report for whether `requirements.mark-complete` applied.

## Self-Check: PASSED

- Commits 3a8b61c, ca8bb8b, c2396f9, 8788ab1 exist on main.
- All 13 debt files, the INDEX rows, and the modified source/test files exist.
