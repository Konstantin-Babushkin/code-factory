---
phase: quick-261116-87p
verified: 2026-11-16T06:30:00Z
status: passed
score: 6/6 must-haves verified
behavior_unverified: 0
---

# Quick 261116-87p (T-0047) Verification Report

**Goal:** `ClaudeUsageReader` skips a malformed assistant usage line and logs one warning, instead of refusing the tick.
**Commit verified:** 840c890
**Status:** passed

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Invalid or timestamp-less usage line yields no TokenUsage; other lines still returned from `usage_for` and `usage_since` | VERIFIED | `_parse_line` raises `_BadUsageError`; `_collect` catches it and continues. `check_skip.py` prints `since ['msg_ok']`, `for ['msg_ok']`. 4 new reader tests pass. |
| 2 | One WARNING per skipped line, message `transcript usage line skipped`, extras `transcript`, `line_number`, `reason`; no content | VERIFIED | `claude_usage.py` `_collect` logs only `path.name`, `line_number` and `str(error)`, which is a fixed literal. `check_skip.py` prints `content_logged False`. The no-content test asserts "many" and "msg_2" are absent. |
| 3 | Tick with a malformed foreign usage line is not refused, reaches WAITING with cost 0.0 | VERIFIED | `test_a_malformed_foreign_usage_line_does_not_refuse_the_tick` passes. It uses the real reader, asserts no "tick refused" records and the skip set `{("session.jsonl", 1)}`. |
| 4 | Unchanged: non-JSON aggregate warning, HOME-missing `UsageFormatError`, tick still refuses when a reader raises | VERIFIED | Diff leaves the non-JSON branch and `_home_missing` untouched. `-k home` gives 2 passed. `check_skip.py` prints `not_json [1, 1]`. `test_unreadable_usage_refuses_the_tick...` passes. |
| 5 | `cli.LOG_FIELDS` lists `transcript` and `line_number` | VERIFIED | Present in the `cli.py` diff. `test_architecture.py -k log_fields` passes. |
| 6 | L24/L25 amended, debt resolved and moved, same commit | VERIFIED | The decision_log diff shows the L24 and L25 text replaced. The debt file is a rename to `resolved/` with `Status: resolved` in HEAD. |

## Acceptance Checks (run by verifier)

| # | Check | Result |
|---|-------|--------|
| 1 | `check_skip.py` | exit 0, the five expected lines match exactly |
| 2 | `-k "(is_skipped and not non_json) or partial_usage_object"` | 4 passed |
| 3 | tick_budget `-k "malformed_foreign...or unreadable_usage_refuses"` | 2 passed |
| 4 | `-k home` | 2 passed |
| 5 | `grep -c "def test_.*_raises"` | 1 |
| 6 | resolved debt file exists, active file gone, `grep -c ^Status: resolved` | 1 |
| 7 | decision-log greps | 0 and 0 |
| 8 | `make verify` | Not re-run (about 6 minutes). The executor reported exit 0 with 2646 passed. The verifier ran `mypy src` (clean) and `ruff check src tests` (clean). |

## Key Links

| From | To | Status |
|------|----|--------|
| `_collect` | `_parse_line` via `except _BadUsageError` | WIRED. It is the only caller. `_bad_line` is removed with no leftover references (grep). |
| `tick._spend_snapshot` | reader | WIRED. The real-reader tick test exercises it with no refusal. |
| log extras | `LOG_FIELDS` | WIRED. |

## Anti-Patterns

No TODO, FIXME, XXX or stub markers were introduced. The `INVALID_RECORD` and `NO_TIMESTAMP` constants are a justified ruff TRY003 workaround. The commit contains only the six intended paths and no `.planning/` or `.code-factory/` files.

## Noted Deviation

The tick test asserts the set of (file, line) skip records instead of a count of one, because a tick scans the transcript twice. The plan documents this deviation and it is acceptable.

## Human Verification

None.

## Gaps

None.

_Verified: 2026-11-16_
_Verifier: Claude (gsd-verifier)_
