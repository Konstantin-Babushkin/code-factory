---
phase: quick-261112-3gf
verified: 2026-11-12T03:00:00Z
status: passed
score: 7/7 must-haves verified
behavior_unverified: 0
overrides_applied: 0
---

# Quick 261112-3gf (T-0005): skip unreadable threads in find_thread - Verification Report

**Goal:** Skip unreadable threads in `T3Client._thread_on_branch`, add `ports.ThreadLookupUncertain`, add four named tests, resolve the debt item, all in one `fix(t3)` commit, exactly as the approved spec says.
**Verified:** 2026-11-12
**Status:** passed
**Re-verification:** No, initial verification

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | A later matching thread is returned even when an earlier show fails with a generic AgentIDEError | VERIFIED | src/code_factory/clients/t3.py show loop has `except AgentIDEError as error` that logs, appends and continues. The scenario prints `match-after-bad: 'mcp:2'`. Test 1 passes. |
| 2 | ThreadLookupUncertain is raised on no match with at least one unreadable thread; it carries branch and thread_ids and names only unreadable ids | VERIFIED | `raise ThreadLookupUncertain(branch, tuple(unreadable))` after the loop. Message check printed `find thread failed: branch cf/T-9 unknown, unreadable threads: mcp:0, mcp:1`. The `unreadable` list only receives ids from the generic-error clause. Test 2 passes. |
| 3 | Returns None with no unreadable thread; ThreadNotFound still skipped silently | VERIFIED | `except ThreadNotFound: continue` is untouched, and the final `return None` follows the `if unreadable` check. The existing vanished-thread and no-match tests still pass (68 passed, none removed). |
| 4 | AgentIDEUnavailable and AgentIDEOutcomeUnknown propagate and stop the scan | VERIFIED | `except AgentIDEUnavailable, AgentIDEOutcomeUnknown: raise` sits before the generic clause. The scenario prints `server-down: AgentIDEUnavailable`. Test 3 passes and asserts no `show mcp:1` call. |
| 5 | Each unreadable thread logs one WARNING "t3 thread unreadable" with thread_id, branch and error extras | VERIFIED | The `logger.warning("t3 thread unreadable", extra={"thread_id", "branch", "error"})` call matches the spec text. Test 4 passes. The scenario prints `warnings: mcp:0,mcp:1`. |
| 6 | ThreadLookupUncertain subclasses AgentIDEError directly, not the transient errors; no tick change | VERIFIED | The ports check printed `True False`. `git diff d5c00f5 -- src/code_factory/tick.py tests/fakes.py` is empty. |
| 7 | Code, tests and debt resolve land in one commit "fix(t3): skip unreadable threads in find_thread"; spec and plan copies not committed | VERIFIED | HEAD d16a6f6 has exactly that subject. It touches INDEX.md, the debt rename, t3.py, ports.py and test_t3_client.py. `git ls-files T-0005-spec.md T-0005-plan.md` is empty. The only untracked path is `.planning/quick/`. |

**Score:** 7/7 truths verified, 0 present but behavior-unverified.

## Acceptance Checks

| Check | Command | Result | Status |
|-------|---------|--------|--------|
| 1. Scenario | `uv run python .../01-discuss/scenario.py` | The four expected lines, byte for byte: `match-after-bad: 'mcp:2'`, `warnings: mcp:0,mcp:1`, `no-match-with-bad: ThreadLookupUncertain mcp:0,mcp:1`, `server-down: AgentIDEUnavailable` | PASS |
| 2. Ports subclass | issubclass one-liner | `True False` | PASS |
| 3. Four named node ids | pytest on the four ids | `4 passed in 0.47s` | PASS |
| 4. DEBT-OK one-liner | file, status, INDEX and scan-limit checks | `DEBT-OK` | PASS |
| 5. Whole file | `uv run pytest tests/test_t3_client.py -q` | `68 passed` | PASS |
| 6. Format | `uv run ruff format --check .` | `352 files already formatted` | PASS |
| 7. Types | `uv run mypy` | `Success: no issues found in 110 source files` | PASS |

`make verify` was not re-run (about 4 minutes). The executor reported exit=0 with 2156 passed. Its component gates (ruff format, mypy, the T3 client tests) were re-run above and are clean. The pre-commit hook also runs `make verify` on every commit.

## Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| src/code_factory/ports.py: `class ThreadLookupUncertain(AgentIDEError)` | VERIFIED | Present with the attributes `branch` and `thread_ids`, the exact message, no docstring and no comment. |
| src/code_factory/clients/t3.py: tolerant show loop | VERIFIED | Handlers are ordered ThreadNotFound, then the transient pair, then generic. The import is in sorted position. The title loop, `find_thread`, `show` and the scan limit are unchanged (the diff is 13 added lines in `_thread_on_branch` plus the import). |
| tests/test_t3_client.py: four tests plus `unknown_status_show_json` | VERIFIED | The diff shows only additions; no existing line was removed or changed. A small extra helper, `unreadable_routes`, factors the shared routes for tests 1, 2 and 4. This is a benign deviation from the plan text. |
| resolved debt item | VERIFIED | It was moved with `git mv` (rename, similarity 94%). It has `Status: resolved` and a `Resolved in:` line. The INDEX row moved from Active to the top of Resolved. The scan-limit item is untouched. |

## Key Links

| From | To | Status |
|------|----|--------|
| t3.py to ports.py (`raise ThreadLookupUncertain(branch, tuple(unreadable))`) | WIRED |
| transient errors caught before the generic clause | WIRED |
| tick.py `PERMANENT_RUN_ERRORS` covers `AgentIDEError`, no tick edit | WIRED (tick.py diff vs base is empty) |
| INDEX.md to the resolved file | WIRED |

## Requirements Coverage

| Requirement | Status | Evidence |
|-------------|--------|----------|
| T-0005 spec rules 1-6, the new exception, the four tests, debt bookkeeping, non-goals | SATISFIED | See the truths above. The non-goals hold: no change to the scan limit, tick, `show()`, the status mapping or `tests/fakes.py`. |

## Anti-Patterns Found

None. The diff contains no TODO, FIXME, XXX or stub markers, and no `--no-verify` bypass is indicated.

## Human Verification Required

None.

## Gaps Summary

No gaps. The behavior-dependent invariants (a later match wins, the transient errors stop the scan, the uncertain error replaces None) are each exercised by a passing named test and by the end-to-end scenario, not just by symbol presence.

---

_Verified: 2026-11-12_
_Verifier: Claude (gsd-verifier)_
