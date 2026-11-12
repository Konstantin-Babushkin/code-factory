---
phase: quick-261112-3gf
plan: 01
subsystem: t3-client
tags: [find_thread, t3, error-handling, tech-debt]
requires: []
provides:
  - "ports.ThreadLookupUncertain (AgentIDEError subclass with branch and thread_ids)"
  - "tolerant show loop in T3Client._thread_on_branch"
affects: [src/code_factory/ports.py, src/code_factory/clients/t3.py, tests/test_t3_client.py]
key-files:
  modified:
    - src/code_factory/ports.py
    - src/code_factory/clients/t3.py
    - tests/test_t3_client.py
    - docs/tech_debt/INDEX.md
  moved:
    - docs/tech_debt/resolved/2026-11-09-find-thread-one-bad-thread-aborts.md
decisions:
  - "No match after an unreadable thread raises ThreadLookupUncertain instead of returning None, so start_thread cannot start a duplicate thread"
status: complete
actuals:
  tokens: 6500
  tasks: 2
  commits: 1
plan_head_before: d5c00f50c6ed39226ce80518b7d4bf0d33758ac7
plan_head_after: d16a6f6e0dfd182d13b92e7548a48b3810590231
completed: 2026-11-12
---

# Quick 261112-3gf: Skip unreadable threads in find_thread Summary

One unreadable T3 thread no longer aborts `find_thread`: a generic `AgentIDEError` from `show` is logged and skipped, a later matching thread still wins, and a no-match scan with unreadable threads raises the new `ThreadLookupUncertain`.

## What changed

- `ports.py`: `ThreadLookupUncertain(AgentIDEError)` with `branch` and `thread_ids`, message "find thread failed: branch X unknown, unreadable threads: a, b". Direct subclass of `AgentIDEError`, so tick's `PERMANENT_RUN_ERRORS` already covers it (no tick change).
- `clients/t3.py`: the show loop of `_thread_on_branch` catches `ThreadNotFound` (skip), then `AgentIDEUnavailable, AgentIDEOutcomeUnknown` (re-raise), then generic `AgentIDEError` (WARNING "t3 thread unreadable" with thread_id, branch, error extras; skip). After the loop it raises `ThreadLookupUncertain` if anything was unreadable, else returns None.
- `tests/test_t3_client.py`: four new tests plus the `unknown_status_show_json` helper.
- Debt item `2026-11-09-find-thread-one-bad-thread-aborts` moved to `resolved/`, INDEX row moved. The scan-limit debt item is untouched.

## RED observations

- Scenario before the change printed: match-after-bad: AgentIDEError / warnings: (empty) / no-match-with-bad: AgentIDEError / server-down: AgentIDEUnavailable.
- Before the client change, tests 1, 2 and 4 failed; test 3 (propagate unavailable) passed, as the plan expected.

## Gate results

- Scenario after: match-after-bad: 'mcp:2' / warnings: mcp:0,mcp:1 / no-match-with-bad: ThreadLookupUncertain mcp:0,mcp:1 / server-down: AgentIDEUnavailable (SCENARIO-OK)
- Ports check: `True False`; message check: MSG-OK
- Four named tests: `4 passed in 0.37s`; whole file: `68 passed in 3.96s`
- No removed lines in the test diff; tick.py and tests/fakes.py unchanged
- ruff format --check, ruff check, mypy: clean (`Success: no issues found in 110 source files`)
- DEBT-OK printed
- `make verify`: `2156 passed, 6 deselected in 267.15s (0:04:27)`, exit=0 (also re-run by the pre-commit hook on commit)
- COMMIT-OK printed

## Commit

- d16a6f6 `fix(t3): skip unreadable threads in find_thread` (single commit: code, tests, debt move). T-0005-spec.md and T-0005-plan.md were not committed.

## Deviations from Plan

Minor, not a rule deviation: tests 1, 2 and 4 share a small `unreadable_routes(last_branch)` helper in the test file instead of repeating the four routes three times. The test names, assertions and behavior match the plan.

The `git mv` of the debt file was staged before its Status edit, so the resolved file had to be re-added before committing; the commit holds the final content.

No auth gates. No new debt item filed.

## Known Stubs

None.

## Self-Check: PASSED

- ports.py, t3.py, test_t3_client.py, resolved debt file exist
- Commit d16a6f6 is HEAD on cf/T-0005-2026-11-09-find-thread-one-bad-thread-ab
