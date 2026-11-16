---
phase: quick-261116-6j6
verified: 2026-11-16T00:00:00Z
status: passed
score: 12/12 must-haves verified
covered_files:
  - ".planning/quick/261116-6j6-usage-limit-detection-and-global-pause-t/261116-6j6-PLAN.md"
  - ".planning/quick/261116-6j6-usage-limit-detection-and-global-pause-t/261116-6j6-SUMMARY.md"
  - "src/code_factory/clients/claude_usage.py"
  - "src/code_factory/lifecycle.py"
  - "src/code_factory/task_store.py"
  - "src/code_factory/tick.py"
  - "src/code_factory/usage_pause.py"
  - "src/code_factory/watchdog_checks.py"
covered_digest: "v4:sha256:237e7df5287e072b123b6ab537f3c3723ae863f3371474b10c3e7180ffb461ca"
behavior_unverified: 0
overrides_applied: 0
---

# T-0045 Usage-limit detection and global pause: Verification Report

**Goal:** A Claude run that hits its provider usage limit stops all new dispatch until a pause ends. The limited run consumes no attempt and goes back to `queued` at the same stage. The operator gets one alert and can lift the pause early.
**Verified:** 2026-11-16 (range 6e77d1d..7bf7383, six commits)
**Status:** passed
**Re-verification:** No, initial verification

## Spec acceptance checks (re-run verbatim from the worktree root)

| # | Check | Observed | Status |
|---|-------|----------|--------|
| 1 | Typed detection in client | `1 2026-11-16T10:00:00+00:00` then `0` | PASS |
| 2 | Vendor strings only in client | `0` | PASS |
| 3 | Active pause skips dry run, `unpause` lifts it | `T-0001  skip  -  usage_limit` / `usage pause cleared` / `gone` / `T-0001  dispatch  discuss  slot_free` / `not paused` | PASS |
| 4 | Status shows pause | `1` then `True` | PASS |
| 5 | Expired pause has no effect | `T-0001  dispatch  discuss  slot_free` then `None` | PASS |
| 6 | Config bound | `rc=1` (pause_minutes 0) then `rc=0` (90) | PASS |
| 7 | Nine required tests exist | all nine binding names listed by `--collect-only` (plus 13 extra usage_limit tests) | PASS |
| 8 | Required tests pass | `53 passed, 2672 deselected` for `-k usage_limit` | PASS |
| 9 | Debt resolved, decision logged | `1` then `1`; active file gone | PASS |
| 10 | `make verify` | Not re-run. Reported green at HEAD (2719 passed). I spot-ran `ruff check`, `mypy src` (no issues, 46 files) and `lint-imports` (15 kept, 0 broken): all clean | accepted |

## Observable truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Checks 1-9 behave as written | VERIFIED | table above |
| 2 | A hit with no `report.json` writes or extends the pause BEFORE the task commit, cancels the executor, requeues at the same stage | VERIFIED | `tick.py` `_pause_for_limit`: `write_usage_pause` (line order) then `logger.warning("usage limit hit")`, then `_attempt(executor.cancel)`, then `_apply(UsageLimited)`. Test `test_usage_limit_hit_requeues_without_attempt` asserts queued/same stage/run None, journal reason `usage limit`, cancel log, no feedback file |
| 3 | Replay-safe pause write | VERIFIED | `extended_pause` returns the existing pause when `existing.until >= until`. `test_usage_limit_hit_replay_after_crash` forces `save_transition` to raise once after the pause write, then ticks again: one `usage limit` journal entry, pause file unchanged |
| 4 | Limited run does not touch `stage_attempts`, `attempt` or `last_error` | VERIFIED | `lifecycle._usage_limited` calls `_with(...)` with only `run=None`, `not_before`, `cost_usd`. The failure counter (`stage_attempts`) moves only in the `_run_failed`/`_setup_failed`/`_budget_exceeded` paths. Tick test asserts `(attempt, stage_attempts)` equal before and after. `failure_kind(UsageLimited)` is None. `attempt` is the run counter and rises at the next Dispatch as for any run; this matches the spec |
| 5 | Report-first wins | VERIFIED | `_reconcile`: the limit path runs only when `not (run_dir / REPORT_FILE).is_file()`, else falls through to poll. `test_usage_limit_hit_with_report_applies_report`: no pause file, stage advanced, no `usage limit` journal entry |
| 6 | Limit check precedes per-task budget; no poll/nudge of limited session | VERIFIED | The limit branch returns before `executor.poll`; the budget check sits in the `Running` arm after the poll |
| 7 | Dispatch skip is first reason, in `tick` and `--dry-run`, reconcile/gates/feed continue | VERIFIED | `decide_dispatches` chain starts with `_usage_reason`; `tick.py` and `operations.plan_tick` both call `active_pause_until`; `test_usage_limit_pause_skips_dispatch` and `test_usage_limit_pause_blocks_dispatch_until_it_ends` (boundary: advance PAUSE-1 min still paused, +1 min resumes) |
| 8 | Pause never shrinks; unreadable file counts active from mtime and logs an error | VERIFIED | `health.extended_pause`; `usage_pause.active_pause_until` catches `UsagePauseUnreadableError`, logs `usage pause unreadable`, uses `modified_at + minutes`. Tests `test_usage_limit_pause_extends_never_shrinks`, `test_usage_limit_unreadable_pause_counts_active` pass |
| 9 | Watchdog check `usage_limit_pause` | VERIFIED (see deviation) | `watchdog_checks.usage_limit_pause`: evidence `paused until HH:MM UTC (task <id or ?>)`, key `usage_limit_pause:<until ISO>`, default action alert, wired in `run_checks` and `action_of`; `watchdog._snapshot` fills the pause fields. `test_usage_limit_pause_alert` and the watchdog tests pass |
| 10 | Vendor strings isolated | VERIFIED | check 2 = 0; `_API_ERROR_FLAG` and `_RATE_LIMIT_ERROR` live only in `clients/claude_usage.py`; detection reads typed fields only, no reply text |
| 11 | No TODO / pass / NotImplementedError / unreachable branches added | VERIFIED | grep over the added `src` lines: no matches. The one `assert hit is not None` in `_pause_for_limit` is a type-narrowing invariant, not a dead branch |
| 12 | Nothing under `.planning/` or `.code-factory/` committed in 6e77d1d..HEAD; commit order and trailers | VERIFIED | per-commit `--stat` shows none; six Conventional Commits in the approved order, each with a Co-Authored-By trailer. `git status`: only the untracked `.planning/quick/...` dir |

## Key links

| From | To | Status |
|------|----|--------|
| `tick._last_limit_hit` | `CompositeUsage.limit_hits_for` | WIRED (AGENT stages only; last hit kept on `RunUsage.limit_hit`) |
| `CompositeUsage.limit_hits_for` | `ClaudeUsageReader.limit_hits_for` | WIRED (no reader gives `[]`) |
| `_pause_for_limit` | `store.write_usage_pause` before `_apply` | WIRED |
| `_reconcile_and_dispatch` / `plan_tick` / `status` | `active_pause_until` | WIRED |
| `watchdog._snapshot` | `watchdog_checks.usage_limit_pause` | WIRED |
| `cli` `unpause` handler | `Operations.unpause` -> `store.clear_usage_pause` | WIRED |
| `cli.LOG_FIELDS` | `hit_at`, `until` | WIRED (architecture test on log keys passes) |

## Docs

- Decision L40 "A usage limit hit pauses dispatch" records the ASSUMPTION (`rate_limit` unverified until a real hit), the gate decisions, the accepted 429-burst case and rollback. L24 D-14 and L26 D-06 carry "Amended by L40" notes.
- `workflow.md` section 5, `overview.md` command list and `design/v0.md` (config key, check, `unpause`, deferred bullet) are updated.
- Debt item is `Status: resolved` and moved to `docs/tech_debt/resolved/` in the fix commit, with a `Resolved in` line naming the commit subject.

## Deviations (accepted, not gaps)

1. **Alert subject.** Spec design item 6 says subject `conveyor paused: usage limit`. The implementation yields `watchdog: usage_limit_pause`. The approved plan (`.code-factory/T-0045/plan.md`, "Alert format") states this deviation explicitly: reuse the L26 D-05 `alert_for_finding` format. The task brief names the approved plan as the contract, and L40 records the choice. Evidence text and dedupe key match the spec. A human who wants the literal spec subject would need a follow-up.
2. **Check 10 not re-run.** Relied on the reported green `make verify` plus the lint, type and import-contract spot-checks above.

## Anti-patterns

None found in the changed `src` files (no debt markers, stubs, empty implementations or hardcoded-empty data flowing to output).

## Human verification

None required. Residual risk, already logged in L40: the detection rests on the unverified assumption that a real provider usage limit surfaces as `error: "rate_limit"`. This is a decision-log open item, not a verification gap.

## Gaps Summary

No gaps. The phase goal is achieved in the codebase.

---

_Verified: 2026-11-16_
_Verifier: Claude (gsd-verifier)_
