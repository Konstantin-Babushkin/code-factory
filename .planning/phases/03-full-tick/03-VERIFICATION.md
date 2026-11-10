---
phase: 03-full-tick
verified: 2026-11-10T18:00:00Z
status: human_needed
score: 6/7 must-haves verified
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  previous_score: 5/7
  gaps_closed:
    - "SC5 gap 1: bare AgentIDEError, per-task isolation, WR-03 silent re-queue, WR-01 budget-before-poll (plans 03-16)"
    - "SC5 gap 2: zero-token / <synthetic> transcript records refuse every tick, CR-02 (plan 03-17, 03-18)"
  gaps_remaining: []
  regressions: []
gaps: []
human_verification:
  - test: "SC7 / E2E-02: run `make smoke` with CF_SMOKE_TARGET_REPO, CF_SMOKE_VERIFIER, CF_SMOKE_PRICES set in the factory container"
    expected: "A trivial task reaches a draft PR; operator merges it by hand; the task reaches done and the worktree is gone. Fill 03-UAT.md tests 1-7 from the smoke's probe: lines"
    why_human: "Paid live run against T3, GitHub and a real model; the operator's run. Filed as docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md. CR-02 and WR-05, the two defects that put the run at risk, are now fixed."
---

# Phase 3: Full Tick Verification Report (re-verification)

**Phase Goal:** `code-factory tick` drives a task through the configured pipeline to a draft PR at the final human gate, using two-phase stage executors and a persisted lease so a crash, stall or bad report never double-dispatches or loses a result.
**Verified:** 2026-11-10
**Status:** human_needed (SC7 only: the operator's paid live run)
**Re-verification:** Yes, after gap closure plans 03-16..03-20. Previous: gaps_found, 5/7. Now: human_needed, 6/7 verified, 1 awaiting the operator.

## Gap Re-check

### Gap 1: SC5 poison pill (bare AgentIDEError, isolation, WR-03, WR-01) - CLOSED

Verified in code, not from the summary:

- `tick.py:79-85`: `PERMANENT_RUN_ERRORS` now begins with `AgentIDEError`. In `_attempt` (tick.py:713-724) and `_prepare` (tick.py:594-613) the `TRANSIENT_ERRORS` clause comes first, so `AgentIDEUnavailable` and `AgentIDEOutcomeUnknown` still defer, and any other `AgentIDEError` becomes `RunError` (poll/start) or `CannotStart` (prepare).
- WR-03: `CannotStart` goes to `_fail_setup`, which applies the new `lifecycle.SetupFailed` event (lifecycle.py:76, `_setup_failed` at 358-379, legal only from `queued`). It increments `stage_attempts`, sets `last_error` and `not_before` (backoff), and moves to `FAILED` at `max_attempts`. The silent unbounded re-queue is gone.
- Isolation: `_run_locked` wraps reconcile, the PR gate and dispatch in `_isolated` (tick.py:346-365). An unexpected exception logs `task step failed` with `task_id`, stage, attempt and traceback, writes nothing, and the loop continues. `AssertionError` is re-raised on purpose.
- WR-01: `_reconcile` (tick.py:507-538) polls first and only checks the budget on `Running`; `Finished` and `RunError` carry their cost. Tests at `tests/test_tick_budget.py:159-232` cover finished-over-budget keeps its result, gated run keeps its artifact, errored run is counted, busy run is cancelled.
- Test: `tests/test_tick_errors.py::test_a_bare_ide_error_ends_in_failed_and_starves_no_other_task` is parametrized over show-while-preparing, show-while-polling, send, and start_thread; asserts `FAILED`, `last_error` contains the detail, `stage_attempts == {stage: 3}`, and a second task stays `RUNNING` and is dispatched. Three isolation tests (poll, dispatch, PR gate) assert byte-identical files for the broken task and a log record with `task_id` and `exc_info`. Assertion-propagation test present. All pass in my run (`test_tick_errors.py ........`).
- Residual (accepted, filed): an unclassified non-`AgentIDEError` exception repeats every tick, is never counted, and a RUNNING task can keep its WIP slot. Filed as `docs/tech_debt/active/2026-11-10-unclassified-tick-error-not-counted.md` (Severity must, trigger named). Other tasks are not starved, which is what the SC5 wording "a bad run never wedges the conveyor" needs; the filed debt covers the remainder. Not raised as a gap per the instruction.

### Gap 2: zero-token `<synthetic>` records (CR-02) - CLOSED

- `claude_usage.py:127-136`: `_parse_line` drops a record whose four token fields sum to 0 and returns `None`. A record with only cache-read tokens is kept (test `test_record_with_only_cache_read_tokens_is_kept`).
- I re-ran my earlier reproduction against the current code: a `<synthetic>` zero-usage line gives `usage_since(...) == []` and `run_cost_usd([], {}) == 0`. Before: `UnpricedModelError`. On this machine, 200 real `<synthetic>` records in `~/.claude/projects` all carry a timestamp, so they hit the drop path rather than the missing-timestamp error path.
- Tests: `tests/test_claude_usage.py:284-330` (synthetic dropped, cost 0; zero usage with a real model dropped; synthetic next to a priced line leaves only the priced one) and `tests/test_tick_budget.py:488` (real `ClaudeUsageReader` with a synthetic record: the tick runs, task WAITING, `cost_usd == 0.0`, journal cost 0.0).
- Plan 03-18 (per-provider usage, `usage.CompositeUsage`, `UsageUnknown` is cost-unknown not a refusal) is wired: `Collaborators.usage: CompositeUsage`, `_run_cost` uses `run_provider`, `_spend_snapshot` sums distinct readers. An unpriced real model still refuses the tick (fail closed, L25).
- Missing-item 3 of the old gap (malformed foreign transcript line): the operator has not decided; filed as `docs/tech_debt/active/2026-11-10-foreign-transcript-line-refuses-tick.md` (Severity must). Behavior is unchanged and test-pinned (`test_assistant_usage_without_timestamp_raises`). Not a must_have, so not a gap.

### Other review items weighed in the earlier report

- WR-09 (`outcome: ok` with `goal_met: false` passed the cross-model check): fixed by `reports.VerifierReport.ok_needs_goal_met` (reports.py:36-44), plan 03-17.
- WR-05 (destructive git on a branch the runner did not choose): fixed by `stages/branches.py` (`checked_task_branch`, `checked_verifier_branch`, `ForeignBranchError`), used in `publish_pr.py:63`, `agent.py:236` and `tick._clean_up` (tick.py:495), plan 03-19.
- WR-02, 04, 06, 07, 08, 10, 11, 12 and IN items: filed under `docs/tech_debt/active/` (poll-time-side-effects, invalid-utf8, command-cancel-signals-reused-pid, find-thread, show-fixed-artifact-names, marker-scan, etc.). All exist; INDEX.md present. No must_have is violated by them.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Closed registry for `agent`/`command`/`rebase`/`publish_pr`; executors do I/O only through ports and never write task state; `stages` never imports `task_store` | VERIFIED (regression check) | `stages/registry.py` closed dict; import-linter `Contracts: 9 kept, 0 broken.` I ran it myself. `stages/branches.py` (new) imports only `models` and `ports`. |
| 2 | RunHandle persisted on the lease; crash after start re-attaches; second tick dispatches nothing; overlapping tick refused | VERIFIED (regression check; WR-02 poll-time windows filed as debt) | `tests/test_tick_crash.py` 11 tests pass in my run. |
| 3 | Fake-T3 repeated tick plus `approve` carries a task to the publish gate with a draft PR; gates human/auto/none; `on_reject` reruns with `$feedback` | VERIFIED (regression check) | `tests/test_e2e_pipeline.py` passes in my `make verify`. |
| 4 | `report` validates against `produces`, runner writes; `path` fields copied; prompts render schema, consumed artifacts, `$feedback` | VERIFIED (regression check) | `test_report_command.py`, `test_reports.py`, `test_render.py` pass. `reports.py` gained the verifier `goal_met` rule. |
| 5 | Retry with exponential backoff, `attempt` and `last_error` persisted, `failed` when exhausted; budgets, ESTOP, WIP cap, answer/retry/hold/resume, PR merged/closed/changes-requested | VERIFIED | Both gaps closed above. Classified failures (including bare `AgentIDEError`) are counted, backed off and end `failed`; one task's exception no longer aborts the tick; zero-token records no longer brick cost accounting; finished runs are applied before the budget cancel. |
| 6 | Stall/health in one pure `health` module over a read-only view, used by tick reconcile; no subprocess/network | VERIFIED (regression check) | Import-linter contracts KEPT; `tests/test_health.py` passes. |
| 7 | One real run in the `factory` container takes a trivial task to a draft PR the operator merges by hand | HUMAN NEEDED | `tests/test_smoke_tick.py` exists and is deselected from `make verify` (5 deselected). Paid live run is the operator's. Accepted state, debt file exists. |

**Score:** 6/7 truths verified; SC7 awaits the operator.

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/tick.py` (908 lines) | VERIFIED | `_isolated`, `_fail_setup`, poll-first `_reconcile`, wired from `cli.py` through `Tick(...)`. |
| `src/code_factory/lifecycle.py` `SetupFailed` | VERIFIED | Event, handler, dispatch in `transition`, in the `Event` union. |
| `src/code_factory/clients/claude_usage.py` | VERIFIED | Zero-token drop; works on real `<synthetic>` shape. |
| `src/code_factory/usage.py` | VERIFIED | `CompositeUsage` wired into `Collaborators`; `DefaultReaderMissing` guard. |
| `src/code_factory/stages/branches.py` | VERIFIED | Wired in `publish_pr`, `agent`, `tick._clean_up`. |
| `src/code_factory/reports.py` `VerifierReport` | VERIFIED | `ok_needs_goal_met` validator. |
| `tests/test_tick_errors.py`, `test_claude_usage.py`, `test_tick_budget.py`, `test_usage.py` | VERIFIED | Behavioral, exercise the invariants that were broken. |
| Earlier-phase artifacts (stages, health, gsd, render, task_store, e2e) | VERIFIED (regression) | Covered by the green suite. |

### Key Link Verification

| From | To | Via | Status |
|------|----|-----|--------|
| `Tick._attempt` / `_prepare` | executor errors | `TRANSIENT_ERRORS` then `PERMANENT_RUN_ERRORS` (now includes `AgentIDEError`) | WIRED |
| `Tick._dispatch` | `lifecycle.SetupFailed` | `CannotStart` -> `_fail_setup` -> `_apply` | WIRED |
| `Tick._run_locked` | per-task isolation | `_isolated` around reconcile, PR gate, dispatch | WIRED |
| `Tick._spend_snapshot` | `CompositeUsage.usage_since` / `run_cost_usd` | direct; synthetic records no longer reach pricing | WIRED |
| `Tick._run_cost` | `CompositeUsage.usage_for` via `run_provider` | per-provider reader; `UsageUnknown` -> None cost | WIRED |
| `stages` | `task_store` | forbidden by import-linter | NOT IMPORTED (as required) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full gate | `make verify` | exit 0; `================ 1628 passed, 5 deselected in 121.70s (0:02:01) ================` (previous report: 1514 passed) | PASS |
| mypy strict | `uv run mypy` | `Success: no issues found in 84 source files` | PASS |
| import-linter | `uv run lint-imports` | `Contracts: 9 kept, 0 broken.` | PASS |
| CR-02 reproduction | `ClaudeUsageReader(tmp).usage_since(...)` on a `<synthetic>` zero-usage line, then `run_cost_usd(u, {})` | `[] 0` (was `UnpricedModelError`) | PASS |
| Real-world shape | 200 `<synthetic>` lines under `~/.claude/projects` | all carry `timestamp`, so none hit the missing-timestamp refusal | PASS |

### Probe Execution

No phase-declared probes. Skipped.

### Requirements Coverage

All 23 phase IDs appear in at least one PLAN `requirements:` field (03-01..03-20 checked). No orphans. REQUIREMENTS.md checkboxes are left as they are, per instruction.

| Requirement | Source plan(s) | Status | Evidence |
|-------------|----------------|--------|----------|
| TICK-01 | 03-07, 03-10, 03-11, 03-20 | SATISFIED | test_tick_guards.py (STOP) |
| TICK-02 | 03-05, 03-11, 03-20 | SATISFIED | invalid config / gsd pin tests |
| TICK-03 | 03-03, 03-09, 03-14, 03-16 | SATISFIED | test_tick_reconcile.py (24), test_tick_errors.py |
| TICK-04 | 03-02, 03-11, 03-13, 03-14, 03-19 | SATISFIED | PR-state tests, e2e merged path, branch guard on cleanup |
| TICK-05 | 03-01, 03-03, 03-06, 03-09, 03-16 | SATISFIED | test_tick_dispatch.py, crash tests |
| TICK-06 | 03-01, 03-02, 03-03, 03-09, 03-16 | SATISFIED for dispatch; poll-time windows filed (WR-02 debt) | test_tick_crash.py |
| TICK-07 | 03-02, 03-04, 03-09, 03-16 | SATISFIED | bare `AgentIDEError` and setup failures bounded; unclassified-exception residual is filed debt |
| TICK-08 | 03-02, 03-05, 03-11, 03-14, 03-16, 03-17, 03-18 | SATISFIED (usage-limit pause deferred, D-14, accepted) | test_tick_budget.py, test_usage.py, test_claude_usage.py |
| TICK-09 | none | DEFERRED to idea (D-15), not counted | `docs/ideas/2026-11-09-red-base-check.md` |
| TICK-10 | 03-11, 03-14, 03-20 | SATISFIED (WR-04 invalid UTF-8 filed debt) | test_tick_guards.py |
| REPORT-01, REPORT-02 | 03-01, 03-07, 03-08, 03-17 | SATISFIED | test_report_command.py, test_reports.py |
| PROMPT-01 | 03-08, 03-20 | SATISFIED | test_render.py |
| STAGE-01..04 | 03-01 to 03-19 | SATISFIED in fake e2e; live behavior is SC7 | STAGE-03 `goal_met` rule enforced in the report schema |
| E2E-01 | 03-13, 03-20 | SATISFIED | test_e2e_pipeline.py |
| E2E-02 | 03-15, 03-20 | NOT YET SATISFIED, human needed | smoke test exists; never run |
| OBS-02 | 03-01, 03-13, 03-16, 03-18 | SATISFIED | test_observability.py; traceback key added to the JSON formatter |
| OPS-11, OPS-12 | 03-07, 03-10, 03-16, 03-20 | SATISFIED | test_operator_commands.py |
| ARCH-02 | 03-01, 03-02, 03-18 | SATISFIED in code (contract KEPT) | `lint-imports` 9 kept |

Bookkeeping, not a gap: REQUIREMENTS.md checkboxes and the traceability rows still read "Gaps Found" / `[ ]`; updating them is left to the orchestrator after the operator's smoke.

### Anti-Patterns Found

| File | Pattern | Severity | Impact |
|------|---------|----------|--------|
| `src/` | `TBD` / `FIXME` / `XXX` markers | none found | clean |
| `tick.py` `_isolated` | catch-all writes no state; unclassified exception repeats each tick | INFO (filed debt, must) | does not starve other tasks |
| `claude_usage.py` | malformed foreign transcript line refuses tick | INFO (filed debt, must, operator undecided) | fail-closed, pinned by test |
| WR-02 and the other review findings | see `docs/tech_debt/active/` | INFO (filed) | not must_have violations |

### Human Verification Required

1. **SC7 / E2E-02 live conveyor smoke.** Run `make smoke` with `CF_SMOKE_TARGET_REPO`, `CF_SMOKE_VERIFIER`, `CF_SMOKE_PRICES` set, in the `factory` container. Expected: a trivial task reaches a draft PR, the operator merges it by hand, the task reaches `done`, the worktree is gone. Then fill `03-UAT.md` tests 1-7 (D-13 cost vs hand-summed usage, D-16 gsd probes, PATH for `code-factory report`, verifier model). Why human: paid, external services (T3, GitHub, a real model). Tracked in `docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md`.

### Gaps Summary

Both previous gaps are closed in the code and pinned by behavioral tests that fail without the fix. Previously passed truths (SC1-SC4, SC6) show no regression: `make verify` is green at 1628 tests (up from 1514), mypy strict is clean over 84 files, and all nine import-linter contracts are KEPT. The only open item is SC7 / E2E-02, the operator's paid live run, which is accepted state and filed as debt. Status is `human_needed`.

---

_Verified: 2026-11-10_
_Verifier: Claude (gsd-verifier)_
