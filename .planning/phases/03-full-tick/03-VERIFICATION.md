---
phase: 03-full-tick
verified: 2026-11-10T12:00:00Z
status: gaps_found
score: 5/7 must-haves verified
behavior_unverified: 0
overrides_applied: 0
re_verification: false
gaps:
  - truth: "SC5: retry with backoff, attempt count and last_error persisted, ending in failed when exhausted; a bad run never wedges the conveyor"
    status: failed
    reason: "CR-01 confirmed in code. T3Client raises plain AgentIDEError (unrecognised non-zero exit, 'unexpected output shape', 'unknown thread status'). tick._attempt catches only TRANSIENT_ERRORS (AgentIDEUnavailable, AgentIDEOutcomeUnknown) and PERMANENT_RUN_ERRORS (no AgentIDEError base). Tick._run_locked has no per-task try/except, so the exception unwinds Tick.run(). The task stays RUNNING, no attempt is counted, no last_error is written, and the next tick re-raises on the same task first: unbounded, other tasks starved. No test feeds a generic AgentIDEError through tick (only tests/test_fakes.py and tests/test_init.py construct one)."
    artifacts:
      - path: "src/code_factory/tick.py"
        issue: "PERMANENT_RUN_ERRORS lacks AgentIDEError; _run_locked has no per-task isolation; _prepare re-queues silently (WR-03)"
      - path: "src/code_factory/clients/t3.py"
        issue: "_failure/show/start_thread/send raise bare AgentIDEError on unrecognised output"
    missing:
      - "Classify bare AgentIDEError as a permanent run error (counted, backed off) after the transient subclasses in except order"
      - "Isolate each task's reconcile/dispatch in _run_locked so one task's exception cannot abort the tick; log task_id with traceback"
      - "Table test: generic AgentIDEError from show/send/start through tick ends in failed after max_attempts and does not starve a second task"
  - truth: "SC5: budgets (per-task, per-day) behave as in design v0 on real data"
    status: failed
    reason: "CR-02 reproduced. Claude Code writes assistant records with model '<synthetic>' and an all-zero usage block (found in ~/.claude/projects on this machine). ClaudeUsageReader.usage_since keeps them; run_cost_usd raises UnpricedModelError('<synthetic>') because it is not in config.prices; Tick._spend_snapshot turns that into CostUnknownError and refuses the whole tick before reconcile and dispatch. I reproduced it with a one-line synthetic transcript: usage_since returned the record, run_cost_usd(..., {}) raised UnpricedModelError. grep for 'synthetic' in src and tests finds nothing. In the factory container the claude home holds the factory's own sessions, so any interrupted or errored turn can brick every later tick that UTC day. This also puts the SC7 live run at risk."
    artifacts:
      - path: "src/code_factory/clients/claude_usage.py"
        issue: "_parse_line keeps zero-token records"
      - path: "src/code_factory/health.py"
        issue: "run_cost_usd demands a price for every model seen, including zero-usage ones"
    missing:
      - "Drop zero-token records in the usage reader (or ignore them in run_cost_usd unpriced detection)"
      - "Test with a '<synthetic>' zero-usage record: tick still runs and cost is 0"
      - "Decide whether a malformed foreign transcript line (missing timestamp) should refuse the tick or be skipped and counted"
human_verification:
  - test: "SC7 / E2E-02: run `make smoke` with CF_SMOKE_TARGET_REPO, CF_SMOKE_VERIFIER, CF_SMOKE_PRICES set in the factory container"
    expected: "A trivial task reaches a draft PR; operator merges it by hand; the task reaches done and the worktree is gone. Fill 03-UAT.md tests 1-7 from the smoke's probe: lines"
    why_human: "Paid live run against T3, GitHub and a real model; the operator skipped it at the 03-15 checkpoint. Fix CR-02 first or the run may refuse to tick."
---

# Phase 3: Full Tick Verification Report

**Phase Goal:** `code-factory tick` drives a task through the configured pipeline to a draft PR at the final human gate, using two-phase stage executors and a persisted lease so a crash, stall or bad report never double-dispatches or loses a result.
**Verified:** 2026-11-10
**Status:** gaps_found (SC7 additionally needs the operator's paid run)
**Re-verification:** No, initial verification

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Closed registry for `agent`/`command`/`rebase`/`publish_pr`; executors do I/O only through ports, never write task state; `stages` never imports `task_store` | VERIFIED | `stages/registry.py` `build_executors` returns a closed `dict[StageKind, StageExecutor]` with exactly the four kinds. The protocol is `prepare/start/poll/cancel/workdir` (start returns `Started`, poll returns `Running\|Finished\|RunError`), a refinement of the roadmap's `start/poll` wording. Import-linter contract "stages import no store, rules, app layer or client" is in `pyproject.toml` and KEPT in my `make verify` run. |
| 2 | RunHandle persisted on the lease keyed task+stage+attempt; crash after start re-attaches; second tick dispatches nothing; overlapping tick refused by the lock | VERIFIED (with warning WR-02) | `RunLease` (models.py:108) with `run_id = run_key(stage, attempt+1)` (lifecycle.py:181). `tests/test_tick_crash.py` has 11 crash-window tests (after intent save, after start_thread, after send, unknown outcome before/after record, after artifact write, before/inside StageDone save, after command spawn, after PR create, two idle ticks change no file). `LockHeldError` tested in test_task_store.py:199 and test_tick_guards.py:282. E2E test asserts `replays_checked >= 7` and unique run ids. Poll-time crash windows (rebase settle, nudge/send) are not replay-safe per review WR-02; not reproduced by me, code read only. |
| 3 | Fake-T3 repeated tick plus `approve` carries a task through the default pipeline to the publish gate with a draft PR; gates human/auto/none; `on_reject` reruns with `$feedback` | VERIFIED | `tests/test_e2e_pipeline.py`: dispatched stages `discuss, plan, implement, rebase, verify_cmd, verify_review, review`; one draft PR whose body equals `review.md`; auto gate advances on low ambiguity and waits on high; reject reruns implement with notes; merged PR ends the task. Passed in my `make verify` run. |
| 4 | `report <task> <stage> --file` validates against `produces` schema, runner writes, invalid rejected with the error; `path` fields copied into the store; prompts render `$produces_schema`, consumed artifacts, `$feedback` | VERIFIED | `tests/test_report_command.py` (path copy, rewrite, outside-worktree and symlink rejection, size caps, invalid-report rejection, accepted while tick lock held), `tests/test_reports.py`, `tests/test_render.py`; `render.py` carries `feedback` and `produces_schema` inputs. All pass. |
| 5 | Retry with exponential backoff, attempt count and `last_error` persisted, failed when exhausted; running stage with attempts left and no lease is re-dispatched; budgets, ESTOP, WIP cap, answer/retry/hold/resume, PR merged/closed/changes-requested | FAILED | Core rules exist and pass tests: `health.backoff_seconds` (exponential, capped), `tests/test_tick_budget.py`, `test_tick_gates.py`, `test_tick_guards.py` (STOP), `test_operator_commands.py`, debt `run-failed-redispatch-gap` is in `docs/tech_debt/resolved/`. But two defects break it on real data: CR-01 (poison-pill AgentIDEError, no bounded retry) and CR-02 (`<synthetic>` zero-usage records refuse every tick). Both confirmed, see gaps. WR-01 also confirmed at tick.py:446-452: over-budget check runs before `poll`, so a finished run's report is discarded and `retry` cannot recover (cost_usd never reset). |
| 6 | Stall/health in one pure `health` module over a read-only view, used by tick reconcile; imports neither `lifecycle` nor the store writer; no subprocess/network | VERIFIED | `health.py` (97 lines) imports only `models`; contracts "health imports no rules, store or client" and ARCH-02 forbidden-modules include `code_factory.health`; both KEPT. `Tick._check_health` consumes it. `tests/test_health.py` passes. |
| 7 | One real run in the `factory` container takes a trivial task to a draft PR the operator merges by hand | UNCERTAIN (human) | `tests/test_smoke_tick.py` exists and is deselected from `make verify` (5 deselected). `03-UAT.md` status partial, 7 of 7 pending; operator skipped the paid run. No evidence a real draft PR was produced. Tracked in `docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md`. Not a code defect, needs the operator. |

**Score:** 5/7 truths verified (SC5 failed, SC7 awaits the operator)

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/code_factory/tick.py` (816 lines) | Reconcile + dispatch for every kind | VERIFIED, one wiring gap | Substantive and wired through `cli.py:457-459` (`Tick(operations.store, collaborators, ...)`). Missing per-task isolation (CR-01). |
| `src/code_factory/stages/{agent,agent_run,command,rebase,publish_pr,registry,worktree}.py` | Four executors | VERIFIED | Real implementations, covered by test_stage_*.py. |
| `src/code_factory/health.py` | Pure health + cost + backoff | VERIFIED | Pure; cost helper fails on `<synthetic>` (CR-02). |
| `src/code_factory/clients/claude_usage.py` | D-13 token reader | HOLLOW on real data | Works on fixtures; keeps zero-usage `<synthetic>` records (CR-02). Also debt `claude-transcript-fixture-derived`. |
| `src/code_factory/clients/gsd.py`, `reports.py`, `render.py`, `task_store.py` writers | Version pin, schema, rendering, artifact writers | VERIFIED | Tests pass. |
| `tests/test_e2e_pipeline.py`, `tests/test_smoke_tick.py` | E2E-01 fake run; E2E-02 opt-in smoke | E2E-01 VERIFIED; smoke exists, never run | See SC7. |

### Key Link Verification

| From | To | Via | Status |
|------|----|-----|--------|
| `cli.py` | `Tick` | `handle_tick_run(Tick(...))` when `tick` without `--dry-run` | WIRED |
| `cli.py` | `ClaudeUsageReader` | `usage=ClaudeUsageReader.from_environ(environ)` (cli.py:428) | WIRED |
| `Tick._spend_snapshot` | `usage_since` / `run_cost_usd` | direct | WIRED, breaks on synthetic records |
| `Tick._attempt` | executor errors | `TRANSIENT_ERRORS` / `PERMANENT_RUN_ERRORS` | PARTIAL: bare `AgentIDEError` unhandled |
| `stages` | `task_store` | forbidden by import-linter | NOT IMPORTED (as required) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full gate | `make verify` | ruff clean, format clean, mypy 79 files clean, import-linter contracts KEPT, `1514 passed, 5 deselected in 131.57s`, exit 0 | PASS |
| CR-02 reproduction | `ClaudeUsageReader(tmp).usage_since(...)` on a `<synthetic>` zero-usage line, then `run_cost_usd(u, {})` | usage returned the record; `UnpricedModelError: no price ... for model(s): <synthetic>` | FAIL (defect confirmed) |
| CR-01 | Code read: `_run_locked` (tick.py:265-311) has no try/except; `_attempt` (tick.py:626-639) excludes `AgentIDEError` | exception escapes `Tick.run()`; `cli.handle_tick_run` catches only `LockHeldError` | FAIL (defect confirmed by reading; not executed) |

### Probe Execution

No phase-declared probes (`scripts/*/tests/probe-*.sh`). Skipped.

### Requirements Coverage

All 23 phase IDs appear in at least one PLAN `requirements:` field. No orphans: every ID REQUIREMENTS.md maps to Phase 3 is claimed by a plan.

| Requirement | Source plan(s) | Status | Evidence |
|-------------|----------------|--------|----------|
| TICK-01 | 03-07, 03-10, 03-11 | SATISFIED | STOP tests in test_tick_guards.py |
| TICK-02 | 03-05, 03-11 | SATISFIED | invalid config / gsd mismatch tests |
| TICK-03 | 03-03, 03-09, 03-14 | SATISFIED | test_tick_reconcile.py (24 tests) |
| TICK-04 | 03-02, 03-11, 03-13, 03-14 | SATISFIED | PR-state tests, e2e merged path |
| TICK-05 | 03-01, 03-03, 03-06, 03-09 | SATISFIED | test_tick_dispatch.py, crash tests |
| TICK-06 | 03-01, 03-02, 03-03, 03-09 | SATISFIED for dispatch; poll-time windows WR-02 | test_tick_crash.py |
| TICK-07 | 03-02, 03-04, 03-09 | BLOCKED in part | bounded for classified errors only; CR-01 |
| TICK-08 | 03-02, 03-05, 03-11, 03-14 | BLOCKED in part | usage-limit pause deferred (D-14, accepted); budgets refuse on `<synthetic>` (CR-02) |
| TICK-09 | none | DEFERRED to idea (D-15), not counted | `docs/ideas/2026-11-09-red-base-check.md` |
| TICK-10 | 03-11, 03-14 | SATISFIED | test_tick_guards.py:214; WR-04 (invalid UTF-8) is filed debt, not yet fixed |
| REPORT-01, REPORT-02 | 03-01, 03-07, 03-08 | SATISFIED | test_report_command.py, test_reports.py |
| PROMPT-01 | 03-08 | SATISFIED | test_render.py |
| STAGE-01..04 | 03-01 to 03-13 | SATISFIED in fake e2e | STAGE-03 verifier-different-model only exercised with fakes |
| E2E-01 | 03-13 | SATISFIED | test_e2e_pipeline.py |
| E2E-02 | 03-15 | NOT SATISFIED | REQUIREMENTS.md correctly leaves `[ ]` / Pending |
| OBS-02 | 03-01, 03-13 | SATISFIED | test_observability.py; IN-01 (formatter drops extras and tracebacks) is a note |
| OPS-11, OPS-12 | 03-07, 03-10 | SATISFIED | test_operator_commands.py |
| ARCH-02 | 03-01, 03-02 | SATISFIED in code | contract KEPT. Bookkeeping: REQUIREMENTS.md line 60 still `[ ]` though the traceability row says Kept |

### Anti-Patterns Found

| File | Pattern | Severity | Impact |
|------|---------|----------|--------|
| `src/code_factory/tick.py` | No per-task exception isolation | BLOCKER | CR-01 |
| `src/code_factory/clients/claude_usage.py` | Zero-usage records kept | BLOCKER | CR-02 |
| `src/code_factory/tick.py:446-452` | Budget check before poll discards a finished report; cancel is a no-op for agents | WARNING | WR-01, confirmed |
| `src/code_factory/tick.py:503-542` | Silent unbounded re-queue on setup error/ThreadNotFound, no `last_error` | WARNING | WR-03 |
| `src/code_factory/task_store.py:166-182` | `read_task` misses `UnicodeDecodeError` | WARNING | WR-04, confirmed; filed as debt (must) |
| WR-02, 05, 06, 07, 08, 09, 10, 11, 12 | per 03-REVIEW.md | WARNING | Not individually reproduced by me. WR-05 (force-push/delete on a t3-reported branch) and WR-09 (`outcome: ok` with `goal_met: false` passes the cross-model check) are the ones to weigh before the first real run. |
| TBD/FIXME/XXX | none found in `src/` | clean | |

Process notes: CR-01 and CR-02 are not filed in `docs/tech_debt/` yet. Per CLAUDE.md a blocker is fixed or surfaced, not parked. Plans 03-01..03-12 have no separate RED commits (feat commits carry tests; the hook forbids `--no-verify`); noted, not scored.

### Human Verification Required

1. **SC7 / E2E-02 live conveyor smoke.** Run `make smoke` with `CF_SMOKE_TARGET_REPO`, `CF_SMOKE_VERIFIER`, `CF_SMOKE_PRICES` set. Expected: draft PR, hand merge, task `done`, worktree gone; then fill 03-UAT.md tests 1-7 (D-13 cost vs hand-summed usage, D-16 gsd probes, PATH for `code-factory report`, verifier model). Why human: paid, external services. Do this after CR-02 is fixed.

### Gaps Summary

The pure core, executors, gates, reports, health module and import contracts are real, wired from the CLI, and covered. `make verify` passes (1514). The fake-T3 end-to-end run to a draft PR holds, so SC1-SC4 and SC6 are met.

Two confirmed defects keep SC5 and the goal's "bad run never wedges the conveyor" from holding on real data. CR-01: one unclassified `AgentIDEError` aborts the tick every time and starves all tasks, with no attempt counted. CR-02: one zero-usage `<synthetic>` Claude record makes cost accounting refuse every tick for the rest of the UTC day. Both are small fixes (add the error to the permanent tuple plus per-task isolation; drop zero-token records) and both need a test. They are also the most likely things to break the SC7 live run, so fix them before spending on it. SC7 itself stays open for the operator.

Suggested closure: `/gsd-plan-phase 03 --gaps` for CR-01, CR-02 and WR-01. WR-03, WR-05 and WR-09 are worth folding into the same plan; the rest can go to the debt backlog.

---

_Verified: 2026-11-10_
_Verifier: Claude (gsd-verifier)_
