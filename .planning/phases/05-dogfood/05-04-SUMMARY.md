---
phase: 05-dogfood
plan: 04
subsystem: journal
tags: [journal-facts, failure-kind, diff-stat, models, decision-log]
requires:
  - phase: 05-dogfood
    provides: 05-01 runner_sha on the journal line, 05-03 stage names, L28 open
provides:
  - FailureKind (10 values) and JournalEntry.failure, written by tick _commit and Operations._steer
  - lifecycle.failure_kind(event, stage) and RunFailed.is_stalled
  - DiffStat, JournalEntry.diff, SourceControl.diff_stat (port, git client, fake, contract case)
  - JournalEntry.models from the run's token usage (usage.run_models, tick RunUsage)
  - L28 group "Score facts (D-12..D-15)", v0 section 5 and 7 text
affects: [05-05, 05-06]
tech-stack:
  added: []
  patterns: [pure classification over event type and stage role flags, fact capture that logs and records null instead of failing]
key-files:
  created:
    - tests/test_journal_facts.py
  modified:
    - src/code_factory/models.py
    - src/code_factory/lifecycle.py
    - src/code_factory/tick.py
    - src/code_factory/operations.py
    - src/code_factory/usage.py
    - src/code_factory/ports.py
    - src/code_factory/clients/git.py
    - src/code_factory/cli.py
    - tests/fakes.py
    - tests/test_lifecycle.py
    - tests/test_models.py
    - tests/test_usage.py
    - tests/test_git_client.py
    - tests/test_ports_contract.py
    - tests/test_architecture.py
    - tests/test_operator_commands.py
    - docs/design/v0.md
    - docs/architecture/decision_log.md
key-decisions:
  - "D-13: ten closed failure kinds, classified from event type and stage kind/role flags, never a stage id"
  - "D-12: Operations._steer writes failure with the same function as tick _commit (flagged ASSUMPTION in L28)"
  - "D-15: diff read when the publish stage finishes; models from TokenUsage.model, configured model for a provider with no reader"
requirements-completed: [DOG-05]
status: complete
completed: 2026-11-11
actuals:
  tokens: 14000
  tasks: 3
  commits: 3
---

# Phase 5 Plan 4: Score facts on the journal Summary

Every journal line of a failing transition now carries one of ten closed `failure` kinds chosen by the pure `lifecycle.failure_kind(event, stage)`, the publish line carries the delivered `diff` (`git diff --numstat <base>...HEAD`), and run-end lines carry the sorted distinct `models` of the run.

## Tasks

1. Tracer, failure kinds: `c6934eb`. `FailureKind`, `failure_kind`, `RunFailed.is_stalled`, `_commit` and `_steer` writers, `LOG_FIELDS`.
2. Diff size and models: `35b9130`. `DiffStat`, `SourceControl.diff_stat` on port, git client, fake and contract suite; `usage.run_models`; `RunUsage` replaces the bare run cost through tick.
3. v0 sections 5 and 7, L28 "Score facts" group: `efc2674`.

## Planner choices (as built)

- D-13 enum: the eight CONTEXT names plus `stage_failed` and `run_error`. `stalled` covers both health verdicts (stalled and timed out); the reason text says which.
- Kinds come from the event and the stage spec (`kind`, `verifier`, `acceptance`), never a stage id. A health failure is marked on the event (`RunFailed.is_stalled`).
- D-12 writer: `Operations._steer` also writes `failure`. This is an ASSUMPTION about the operator's intent and is flagged in L28 for the operator to confirm or overrule.
- D-15 diff: captured when the publish stage finishes (any finish, not only `ok`; a re-publish after a reject records a new diff, last one wins). Binary files count as one file with 0 and 0.
- D-15 models: `run_models` falls back to the configured model only for an `agent` stage (a command stage with an unknown provider names no model). The fallback mirrors `run_provider`: verifier stage uses `config.verifier`, any other stage uses `config.t3`, absent config gives an empty list.
- `RunUsage(cost_usd, models)` replaced the bare run cost in `SpendSnapshot`, `_reconcile`, `_check_health`, `_apply_finished`, `_apply_failure` and `_fail_over_budget`; transcripts are still read once per tick. `_apply_failure` takes `usage: RunUsage | None` instead of `cost_usd`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Test-only helper outside the plan list**
- **Found during:** Task 2
- **Issue:** ruff TRY003 rejected a long exception message in the fake.
- **Fix:** `invalid_ref_error()` helper in `tests/fakes.py` (a file the plan already lists).
- **Commit:** `35b9130`

**2. [Test shape] Tracer log assertions filter by journal reason**
- In a full-suite run the `code_factory` logger is already at INFO from earlier CLI tests, so `caplog` also held the earlier dispatch line. The assertions now filter `task transition` records by `reason`. Behavior unchanged.

Otherwise the plan ran as written. No new dependency.

## Verification

- `make verify`: `2049 passed, 6 deselected in 203.34s (0:03:23)`, exit 0 (ruff, format, mypy strict, import-linter, marker scan clean). The pre-commit hook re-ran it on all three commits.
- Acceptance greps: `class FailureKind` 1 line, `len(FailureKind)` 10 (asserted by test); `def failure_kind` and `is_stalled: bool = False` in lifecycle; `failure_kind(` in tick and operations; `"failure"` and `"models"` in `LOG_FIELDS`; `def diff_stat` in ports, git client and fake (3 lines); `numstat` only in `clients/git.py`; `diff_stat` in `SOURCE_CONTROL_METHODS`; `class DiffStat`, `def run_models`, `class RunUsage` present; docs mention `failure_kind`, `runner_sha`, D-12..D-15 and `scores.jsonl`.
- Threat T-05-04-01: `failure`, `diff`, `models` exist only on `JournalEntry`, built in `Tick._commit` and `Operations._steer`; stage reports derive from `FrozenModel` (`extra="forbid"`) so a report that carries them is rejected. T-05-04-02/03: covered by the diff-error, no-base-sha and `-` ref tests (real and fake).

## Tracer feedback gate

Self-approved: the tracer's own verify (journal-facts, lifecycle, models, operator-command tests plus `make verify`) passed before expansion work, per the orchestrator instruction.

## Unverified

- Nothing in this plan needs live T3, Docker or network. `git diff --numstat` ran against real temp repos (text, binary, moved base, unknown sha); a real factory run that journals `diff` and `models` end to end is plan 05-06.
- That a real Claude transcript yields the model ids the price table keys on is unchanged from L25; only fakes supplied `TokenUsage.model` here.

## Debt and ideas filed

None.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register.

## Self-Check: PASSED

Commits `c6934eb`, `35b9130`, `efc2674` exist; `tests/test_journal_facts.py` present.
