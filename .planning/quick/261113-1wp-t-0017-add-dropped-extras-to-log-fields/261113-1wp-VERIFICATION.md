---
phase: quick-261113-1wp
verified: 2026-11-13T02:00:00Z
status: passed
score: 7/7 must-haves verified
covered_files:
  - ".planning/quick/261113-1wp-t-0017-add-dropped-extras-to-log-fields/261113-1wp-PLAN.md"
  - ".planning/quick/261113-1wp-t-0017-add-dropped-extras-to-log-fields/261113-1wp-SUMMARY.md"
  - "src/code_factory/cli.py"
  - "tests/test_architecture.py"
  - "tests/test_tick_tracer.py"
covered_digest: "v4:sha256:7c7a134e6110670bcb6b84ab16a57bce3b992d7a31e4f791ad7f240cb2adaed0"
behavior_unverified: 0
overrides_applied: 0
---

# T-0017: add dropped extras to LOG_FIELDS Verification Report

**Phase Goal:** Every key the runner passes as a logging extra reaches the JSON log line (worktree, base_ref, base_sha, operation, error added to LOG_FIELDS), guarded by an AST test and a formatter test, with the OBS-02 amendment and the debt item resolved, in one commit (fffda29).
**Verified:** 2026-11-13
**Status:** passed
**Re-verification:** No, initial verification. Diff compared against 97d4755.

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | A record carrying the five keys emits all five with their values | VERIFIED | The spec check-1 one-liner printed `['base_ref', 'base_sha', 'error', 'operation', 'worktree']`. `test_log_formatter_keeps_worktree_and_git_context_keys` asserts the values and passes. |
| 2 | Extras outside LOG_FIELDS are still dropped (prompt) | VERIFIED | The new formatter test asserts `"prompt" not in payload`. The existing prompt-drop test is untouched and passes (43 passed). |
| 3 | Every literal extra key anywhere under src/code_factory (clients/ included) is in cli.LOG_FIELDS, and the guard fails when one is missing | VERIFIED | `test_every_logged_extra_key_is_in_log_fields` scans `PACKAGE_DIR.rglob("*.py")` with no exempt dirs and passes. Mutation check: removing `"base_sha"` from LOG_FIELDS made it fail with `['base_sha'] == []`. The file was restored afterwards and `git status` shows no src changes. |
| 4 | JsonLogFormatter.format is unchanged; LOG_FIELDS grows by five entries | VERIFIED | `git diff 97d4755 fffda29 -- src` shows five added tuple lines only. |
| 5 | OBS-02 amendment is on exactly one T-0017 line | VERIFIED | `grep -c T-0017 docs/architecture/decision_log.md` gives 1. The diff touches only the L24 OBS-02 bullet. |
| 6 | The debt item is only in resolved/ with one Status line; INDEX links it under Resolved | VERIFIED | The active file is gone. The resolved file has 1 `Status:` line, `Status: resolved`. INDEX.md has no active row and the resolved row is appended as the last line. |
| 7 | The whole change is one commit with the stated subject; make verify green | VERIFIED | HEAD is fffda29 with the exact subject, and 97d4755 is its parent. The commit touches 6 paths. The working tree shows only untracked `.code-factory/T-0017/` and `.planning/`. `make verify` was not re-run, as instructed. Targeted `pytest tests/test_architecture.py tests/test_tick_tracer.py` gives 43 passed. |

**Score:** 7/7 truths verified (0 behavior-unverified)

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/cli.py` | VERIFIED | Five keys appended after `interval_seconds`. The formatter copies them via the existing `for f in LOG_FIELDS if hasattr(record, f)`. |
| `tests/test_architecture.py` | VERIFIED | Contains `logged_extra_keys`, the scanner self-test and the guard. The guard uses `cli.LOG_FIELDS`. |
| `tests/test_tick_tracer.py` | VERIFIED | Contains the named formatter test. |
| `docs/architecture/decision_log.md` | VERIFIED | Amendment present. |
| `docs/tech_debt/resolved/2026-11-10-json-log-formatter-drops-extras.md` | VERIFIED | `Status: resolved` plus a `Resolved in:` line naming the commit subject. |
| `docs/tech_debt/INDEX.md` | VERIFIED | Row moved from Active to Resolved. |

### Key Link Verification

| From | To | Status | Details |
|------|----|--------|---------|
| tests/test_architecture.py | cli.LOG_FIELDS | WIRED | Imports `cli` and diffs the scanned keys against `set(cli.LOG_FIELDS)`. The mutation check confirms the link is live. |
| cli.py JsonLogFormatter | LOG_FIELDS | WIRED | Behavioral check printed the five keys. |
| INDEX.md | resolved debt file | WIRED | Link target exists. |

### Data-Flow Trace (Level 4)

Not applicable. The log record attributes flow through the real `JsonLogFormatter.format`, which the behavioral check exercised.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Five keys emitted, prompt dropped | check-1 one-liner via `uv run python` | `['base_ref', 'base_sha', 'error', 'operation', 'worktree']` | PASS |
| Guard and formatter tests | `uv run pytest -q tests/test_architecture.py tests/test_tick_tracer.py` | 43 passed | PASS |
| Guard detects a missing key | Temporarily removed `"base_sha"` | Guard failed naming `base_sha` (reverted) | PASS |

### Probe Execution

None declared. Step 7c skipped.

### Requirements Coverage

| Requirement | Source Plan | Status | Evidence |
|-------------|-------------|--------|----------|
| T-0017 | 261113-1wp-PLAN | SATISFIED | Truths 1-7 verified. |

### Anti-Patterns Found

None. The diff contains no TBD, FIXME, XXX, TODO or stub markers. I did not find a fake-done pattern.

### Notes (info only, not gaps)

- The scanner's function-name rule is the exact suffix `_log_extra`, as the spec requires. `TickRunner._log_extra_of` (tick.py:1057) does not match the suffix. I checked independently that all keys it returns (and those of every `*log_extra*` function, async included) are in LOG_FIELDS, so nothing is dropped today. The guard would not catch a future new key in that one function.
- Per the plan, two keys logged from clients/t3.py on main are not in this branch. The guard will report them when the branch is rebased onto main. The orchestrator is to surface this to the operator.
- The commit trailer says "Claude Opus 5.5", as the plan prescribed. This does not affect goal achievement.

### Human Verification Required

None.

### Gaps Summary

No gaps. The goal is achieved: the five dropped keys now reach the JSON log, the allowlist design is preserved, a mutation-tested guard prevents recurrence, and the docs and debt bookkeeping are in the same single commit.

---

_Verified: 2026-11-13_
_Verifier: Claude (gsd-verifier)_
