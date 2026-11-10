---
phase: 03-full-tick
plan: 15
subsystem: smoke
tags: [smoke, e2e, uat, deferred, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "end-to-end run and structured-log contract (03-13), verifier thread decision option-a (03-12)"
provides:
  - "tests/test_smoke_tick.py: opt-in SC7 smoke (pytestmark smoke, deselected by make verify) that installs this build in the factory container, runs one trivial task to a draft PR, waits for a hand merge and checks done and worktree gone"
  - "03-UAT.md with SC7 and the six D-16/D-13 probes recorded as pending"
  - "tech-debt item tracking the deferred paid run"
affects: []
actuals:
  tokens: 7500
  tasks: 2
  commits: 2
key-files:
  created:
    - tests/test_smoke_tick.py
    - .planning/phases/03-full-tick/03-UAT.md
    - docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md
  modified:
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Operator skipped the paid SC7 run at the Task 2 checkpoint; SC7 and E2E-02 stay open and are not marked complete"
requirements-completed: []
duration: 20min
completed: 2026-11-10
status: partial
---

# Phase 3 Plan 15: Opt-in SC7 smoke and UAT record Summary

The SC7 smoke is written and collects, but the paid real run was skipped by the operator, so SC7 and E2E-02 are still open.

## Status

Plan complete except Task 2 (skipped). Task 2 was a `checkpoint:human-action` (paid `make smoke` run plus a hand merge of the draft PR); the operator answered "skip". The smoke was not run and `make smoke` was not invoked.

## Tasks

| Task | Result | Commit |
| ---- | ------ | ------ |
| 1. Opt-in SC7 smoke test | done | a008d7a |
| 2. Operator runs paid smoke, merges PR | skipped by operator | none |
| 3. Record in 03-UAT.md (skip path) | done | see git log (docs(03-15) commit) |

## What was recorded

- `.planning/phases/03-full-tick/03-UAT.md`: test 1 "SC7 real run to a hand-merged draft PR" is `result: pending` (skipped by operator). Tests 2-7 (gsd ROADMAP phase needed, ROADMAP/STATE touched, what /gsd-quick committed, cost_usd vs transcript usage, `code-factory report` PATH, verifier model and send run-id shape) are `pending`, each with the reason that it needs the real run. Summary counts: 7 total, 7 pending. Gaps section states SC7 / E2E-02 are open.
- Filed: `docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md` (Severity: must; trigger: operator runs `make smoke`) with its row in `docs/tech_debt/INDEX.md`. No surprise items: the run did not happen, nothing was observed.

## Deviations from Plan

The plan said tech-debt files are named `2026-11-09-*`; the deferral item is dated 2026-11-10 (today). No other deviation. Prompts untouched (D-16).

## Open for phase verification

- ROADMAP SC7 and requirement E2E-02: pending until the operator runs `make smoke` with `CF_SMOKE_TARGET_REPO`, `CF_SMOKE_VERIFIER`, `CF_SMOKE_PRICES` set and merges the draft PR by hand. E2E-02 is intentionally NOT marked complete in REQUIREMENTS.md.

## Verification

`make verify`: `1514 passed, 5 deselected in 125.21s`.

## Known Stubs

None.

## Threat Flags

None. The smoke never merges (T-03-15-01); no secrets are printed.

## Self-Check: PASSED

- tests/test_smoke_tick.py, 03-UAT.md, the tech-debt item and INDEX row exist.
- Commit a008d7a exists.
