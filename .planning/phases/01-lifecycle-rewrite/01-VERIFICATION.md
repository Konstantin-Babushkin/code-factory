---
phase: 01-lifecycle-rewrite
verified: 2026-11-09T01:30:00Z
status: passed
score: 6/6 must-haves verified
behavior_unverified: 0
overrides_applied: 0
deferred:
  - truth: "Stage-run events are bound to a run id so a stale or duplicate StageDone/RunFailed is rejected (review WR-02)"
    addressed_in: "Phase 3"
    evidence: "Phase 3 goal: 'Two-phase stage executors, RunLease, replay safety, gates, artifacts, reports'"
---

# Phase 1: Lifecycle Rewrite Verification Report

**Phase Goal:** The task lifecycle is data. A yaml stage pipeline (shipped default, or a full `lifecycle:` override in `factory.yaml`) is loaded and validated, task state is `(stage, status)`, and the pure lifecycle interpreter routes a generic `StageDone(outcome)`, with no stage or state name hard-coded outside the pipeline file and `lifecycle.py` (L22: leaf `status.py` holds the Status enum).
**Verified:** 2026-11-09
**Status:** passed (with warnings, none blocking)
**Re-verification:** No, initial verification

## Gate

`make verify` run by the verifier in the worktree: ruff check clean, ruff format check clean (93 files), mypy strict "Success: no issues found in 25 source files", import-linter 4 contracts KEPT (ARCH-01 to ARCH-03 and tests), pytest `625 passed in 20.84s`. Exit 0.

## Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `Stage`/`TaskState` gone; `Task` carries `(stage, status)`; `stage_attempts`/`stage_caps`/`stage_timeout_minutes` key on pipeline stage names; verify passes | VERIFIED | No `class Stage`/`TaskState` in src or tests; `hasattr(models, 'Stage'/'TaskState')` is False. `models.py:113-119` `Task.stage: StageName \| None`, `status: Status`, `stage_attempts: dict[StageName, int]`; `FactoryConfig.stage_caps`/`stage_timeout_minutes: dict[StageName, PositiveInt]`. Unknown config keys rejected at load (`pipeline.py:297-317`; CLI b7 case exits 1 "stage_caps names unknown stage ghost"). Pipeline pinned per task: `pipeline.yaml` written next to `task.yaml` (seen in /tmp store). make verify passes. |
| 2 | `lifecycle.py` pure; one `StageDone(outcome)` plus operator events; named table tests for every transition | VERIFIED | `lifecycle.py` imports only `models`, `status` and stdlib (AST allowlist test plus import-linter contract). `StageDone(outcome: Outcome)` handles ok/fail/needs_human/questions (`lifecycle.py:226-237`), no stage names in it; routing reads `StageSpec.gate/on_fail/on_reject`. `tests/test_lifecycle.py` has parametrized named rows, legal/illegal matrix, default-pipeline walk, 2-stage and gate-free pipelines (all 625 tests pass). Failure counter counts failed runs only; reject leaves it unchanged (`test_rejects_do_not_consume_the_failure_budget`). |
| 3 | Loader rejects at load time: bad `consumes`, bad `gate_field`, unknown placeholder, unknown `kind`, bad `on_reject`/`on_fail` | VERIFIED | Ran `lifecycle check` against override stores: b1 "consumes nothing_produces_this, which no earlier stage produces" exit 1; b2 "gate_field bogus_field is not declared by its own or a consumed schema" exit 1; b3 "prompt uses unknown placeholder $spec" exit 1; b4 "kind: Input should be 'agent', 'command', 'rebase' or 'publish_pr'" exit 1; b5 "on_fail names unknown stage nowhere" exit 1; b6 "on_reject names unknown stage nowhere" exit 1. Each names the stage. `brief` always allowed (`pipeline.py:189`). See warning W-2 on forward targets. |
| 4 | `produces.fields` build typed models via `create_model`; every artifact inherits `outcome`; built-in `verify_log`/`rebase_result` | VERIFIED | `reports.py:62-68` `create_model(..., __base__=StageReport)`; all 7 types mapped (`FIELD_ANNOTATIONS`, enum via `Literal`). Ran against default pipeline: every stage's model has `outcome`; `verify_cmd -> VerifyLog (exit_code, output_tail)`, `rebase -> RebaseResult (base_sha, conflicted_files)`, `review -> StageReport`. 65 report/lifecycle-command tests pass. |
| 5 | `lifecycle dump` prints default; `lifecycle check` validates override (full replace), nonzero exit + offending stage | VERIFIED | `lifecycle dump` printed `default_pipeline.yaml` (7 stages), exit 0, no store needed. `check` on default: "pipeline ok (default): discuss, plan, implement, verify_cmd, verify_review, rebase, review". On a 2-stage override: "pipeline ok (override): draft, ship" (only override stages, no merge). Failing cases above exit 1 with stage name. |
| 6 | Operator commands, `status --json`, `tick --dry-run` work on new shape; WIP cap and alert hooks read gate kind from pipeline; no module outside `lifecycle.py` names a stage/state (AST/import-linter enforced) | VERIFIED | Temp-dir run: `init`, `add` ("T-0001 discuss:queued ..."), `status`, `status --json` (stage, status, resume_status, `waiting_gate_kind`), `tick --dry-run` (dispatch/skip lines, held task skipped), `hold`, `resume`, `cancel`, `approve`/`reject` (illegal on queued: exit 1 with clear message). An override pipeline task (`draft:queued`) also dispatches in `tick --dry-run`. `waiting_gate_kind()` and `_wip_capped_stage()` derive from `StageKind.PUBLISH_PR`/gates in the pinned pipeline (`lifecycle.py:349, 390`); `tests/test_dispatch.py` covers WIP cap per pinned pipeline. `tests/test_architecture.py` scans all `src/code_factory/**/*.py` (clients/ exempt) for default stage ids and Status literals/members, with self-tests proving the scan bites; grep confirms `Status` appears only as a type annotation outside `status.py`/`lifecycle.py` (`operations.py:61`, `models.py`). |

**Score:** 6/6 truths verified, 0 behavior-unverified (transition invariants are exercised by named, passing table tests).

### Deferred Items

| # | Item | Addressed In | Evidence |
|---|------|--------------|----------|
| 1 | Run-id binding of `StageDone`/`RunFailed` (WR-02 replay safety) | Phase 3 | Phase 3 goal names RunLease and replay safety; no Phase 1 criterion requires it. |

## Requirements Coverage

| Requirement | Source Plan | Status | Evidence |
|-------------|-------------|--------|----------|
| PIPE-01 | 01-02, 01-04 | SATISFIED | criterion 1 |
| PIPE-02 | 01-02, 01-04 | SATISFIED | criterion 2 |
| PIPE-03 | 01-01, 01-03 | SATISFIED | criterion 3 |
| PIPE-04 | 01-03 | SATISFIED | criterion 4 |
| PIPE-05 | 01-01, 01-03 | SATISFIED | criterion 5 |
| PIPE-06 | 01-02, 01-05 | SATISFIED | criterion 6 |

All six IDs appear in PLAN frontmatter and in REQUIREMENTS.md (traceability rows 150-155). No orphaned Phase 1 requirements.

## Anti-Patterns

Grep for TBD/FIXME/XXX/TODO/HACK/NotImplemented over `src` and `tests`: no hits (only the word "PLACEHOLDER" in `BUILTIN_PLACEHOLDERS`, a constant name). No stubs found.

## Code Review (01-REVIEW.md) bearing on success criteria

- **WR-01 (reproduced, WARNING).** A `task.yaml` containing invalid UTF-8 (`printf '\xff\xfe\x00'`) makes `status` die with a `UnicodeDecodeError` traceback (exit 1) instead of a per-task load error. An old-shape `task.yaml` (`state:`) is correctly a per-task load error and the other task still lists. Plan 01-02's listed per-task cases (old shape, missing/invalid `pipeline.yaml`, unknown stage) all hold, and no ROADMAP criterion covers corrupt bytes, so this is not a gap. It does weaken the "one bad task must not stop the store" intent; fix in `task_store.read_task` (also `load_config`, `read_prompt`) soon.
- **WR-02 (WARNING, deferred).** Confirmed from `lifecycle.py:226-262`: `StageDone`/`RunFailed` carry no run id and `RunFailed` leaves status `RUNNING` with `run=None`. Replay safety belongs to Phase 3 (RunLease); not a Phase 1 criterion.
- **WR-04 (confirmed, WARNING).** `pipeline.py:200-202` only checks the target exists. Ran an override with `first.on_fail: second` (forward) and `second.on_reject: second`; `lifecycle check` accepted both. Criterion 3's "bad target" is met for unknown targets (the shape it names), but a forward `on_fail` would route to a stage whose `consumes` are unproduced. Recommend requiring target index <= current stage index before Phase 3 runs real pipelines.
- WR-03, WR-05 to WR-11 and the info items do not bear on a Phase 1 success criterion; not treated as gaps. WR-05 (prompts call a nonexistent `report` command and hardcode stage ids) and WR-06 (reject notes may not reach `implement`) are worth handling when Phase 3 builds the runner.

## Human Verification Required

None. All criteria were checked by code reading, test results and live CLI runs.

## Gaps Summary

No gaps. The task lifecycle is data: the default pipeline and an override both load, validate, pin per task and drive `(stage, status)` through one generic `StageDone` interpreter, with the no-names rule enforced by an AST test. Warnings above (WR-01, WR-02, WR-04) are recommended follow-ups, none block Phase 2.

---

_Verified: 2026-11-09_
_Verifier: Claude (gsd-verifier)_
