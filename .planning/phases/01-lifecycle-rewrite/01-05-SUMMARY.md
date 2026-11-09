---
phase: 01-lifecycle-rewrite
plan: 05
subsystem: architecture-guard
tags: [ast, architecture-test, docs, tech-debt]

requires:
  - phase: 01-lifecycle-rewrite
    provides: status.py leaf, pipeline.py default_stages, (stage, status) lifecycle, StageKind in models.py
provides:
  - AST guard: no module names a default-pipeline stage id (StageKind members skipped)
  - AST guard: no module outside status.py and lifecycle.py names a status or accesses Status members
  - design v0, workflow.md, overview.md aligned with L18-L22
  - old-lifecycle docs debt resolved; fixed-artifact-name debt filed
affects: [phase-3]

actuals:
  tokens: 19000
  tasks: 2
  commits: 3

tech-stack:
  added: []
  patterns:
    - "forbidden names derived from default_stages() and Status, so renames update the guard"

key-files:
  created:
    - docs/tech_debt/active/2026-11-07-show-fixed-artifact-names.md
  modified:
    - tests/test_architecture.py
    - docs/design/v0.md
    - docs/architecture/workflow.md
    - docs/architecture/overview.md
    - docs/tech_debt/INDEX.md
  moved:
    - docs/tech_debt/active/2026-11-07-design-docs-old-lifecycle.md -> docs/tech_debt/resolved/

key-decisions:
  - "Scan findings are sorted by line so assertions and messages read in file order (ast.walk is breadth-first)"
  - "v0 hold row lists the holdable statuses (queued, running, waiting, failed) from lifecycle.HOLDABLE_STATUSES, not the plan's looser wording"

requirements-completed: [PIPE-06]

duration: 25min
completed: 2026-11-09
status: complete
---

# Phase 1 Plan 05: AST naming guard and L18-L22 docs Summary

**Two AST scans enforce that only the pipeline yaml names stages and only status.py / lifecycle.py name statuses; design docs now describe the yaml pipeline, `(stage, status)`, the failure counter and the L19 watchdog.**

## L22 operator choice

Read from 01-01-SUMMARY: option-a, no bundle edits. Nothing this plan builds on was edited; no replan needed.

## Accomplishments

- `tests/test_architecture.py`: `NAME_EXEMPT_DIRS`, `STATUS_EXEMPT_FILES`, `KIND_ENUM_CLASS`, `default_stage_ids`, `status_names`, `stage_id_findings`, `status_findings`, `scan_package`, plus five tests (two package scans, two scan self-tests, one anti-vacuity test). Existing import-allowlist tests untouched.
- The real source tree was already clean after plan 01-02: no src change was needed, no exemption added.
- Docs: v0 sections 1, 4-11, 13-15 rewritten; workflow.md section 2 is a mermaid `stateDiagram-v2` over the 8 statuses and sections 3-6 use `(stage, status)` and the L19 watchdog; overview.md adds `status`, `pipeline`, `reports` and the `models`+`status` lifecycle import rule.

## Probe evidence (never committed)

Probe 1, `PROBE = "implement"` appended to `src/code_factory/models.py`:

```
E       assert ["models.py 213: 'implement'"] == []
FAILED tests/test_architecture.py::test_no_module_names_a_default_stage_id
1 failed, 7 passed
```

Probe 2, `PROBE = "queued"` appended to `src/code_factory/models.py`:

```
E       assert ["models.py 213: 'queued'"] == []
FAILED tests/test_architecture.py::test_no_module_outside_status_and_lifecycle_names_a_status
1 failed, 7 passed
```

Each probe was removed by an edit; `git diff --quiet -- src/code_factory/models.py` exited 0 afterwards.

## Task Commits

1. Task 1 (tracer): `2659d44` test(01-05): guard that only the pipeline names stages and only status and lifecycle name statuses
2. Task 2 commit A: `d3df2b9` docs(design): describe the yaml stage pipeline and resolve old-lifecycle docs debt
3. Task 2 commit B: `dbe9975` docs(tech-debt): record fixed artifact names read by show

Tracer gate: the guard's own tests (and the two probes) are the end-to-end verify; they passed before expansion to docs.

## Deviations from Plan

None of consequence. Two small judgment calls:

- **Sorted findings.** The first run of the self-tests failed because `ast.walk` is breadth-first; the scans now sort by line (test-side fix, not a src change).
- **Extra v0 touch-ups.** v0 sections 1 and 8 also said "aligner" and `reject --notes -> back to align`; reworded to discuss / `--respec` so no old vocabulary stays.

## Debt

- Filed: `docs/tech_debt/active/2026-11-07-show-fixed-artifact-names.md` (must; trigger: Phase 3 per-stage artifacts). INDEX row added in the same commit.
- Resolved: `docs/tech_debt/resolved/2026-11-07-design-docs-old-lifecycle.md` (code switch `944aa7b`, docs commit `d3df2b9`); INDEX row moved in the same commit.

## Known Stubs

None.

## Threat Flags

None. T-01-17 mitigated: the status exemption is two named files, the stage-id skip is `StageKind` member values only, neither widened.

## Verification

`make verify`: exit 0 (ruff, format, mypy strict, import-linter, marker scan, pytest 625 passed).

## Self-Check: PASSED

`tests/test_architecture.py`, the resolved debt file and the new active debt file exist; commits `2659d44`, `d3df2b9`, `dbe9975` present in `git log`; the old-state-name grep over the three docs is empty.
