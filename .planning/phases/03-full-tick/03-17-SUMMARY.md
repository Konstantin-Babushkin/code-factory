---
phase: 03-full-tick
plan: 17
subsystem: boundary-validation
tags: [claude-usage, reports, verifier, validation, gap-closure]
requires:
  - phase: 03-full-tick
    provides: "ClaudeUsageReader (03-05), report model and report command (03-07/03-08), fresh-thread verifier (03-12), 03-VERIFICATION gap 2 and review CR-02/WR-09"
provides:
  - "ClaudeUsageReader drops assistant records whose four token counts are all zero (model <synthetic> included) in usage_for and usage_since"
  - "reports.VerifierReport: outcome ok with goal_met false fails validation; report_model_for uses it for verifier stages that have produces"
  - "reports.VERIFIER_PASS_FIELD and build_report_model(base=...)"
  - "pipeline loader rule: a verifier stage must produce a required bool field goal_met"
affects: [03-18, 03-19, 03-20]
actuals:
  tokens: 2250
  tasks: 2
  commits: 2
key-files:
  created: []
  modified:
    - src/code_factory/clients/claude_usage.py
    - src/code_factory/reports.py
    - src/code_factory/pipeline.py
    - tests/test_claude_usage.py
    - tests/test_reports.py
    - tests/test_pipeline.py
    - tests/test_report_command.py
    - tests/test_stage_verifier.py
key-decisions:
  - "Zero-token fix lives in the reader only; health.run_cost_usd still refuses an unpriced model with real tokens (D-13 fail-closed unchanged)"
  - "WR-09 enforced in the stage report model, so the report command and the agent poll share one validator and the agent sees the error in the same turn; tick keeps trusting outcome (L24)"
  - "A malformed foreign transcript line (usage present, timestamp missing) still raises UsageFormatError and refuses the tick; operator decision pending, plan 03-20 files it as debt"
requirements-completed: []
duration: 25min
completed: 2026-11-10
status: complete
---

# Phase 03 Plan 17: Boundary validation Summary

Zero-usage `<synthetic>` Claude transcript records are dropped at the reader, and a verifier report with outcome ok and goal_met false is rejected by the report model on both report paths.

## Tasks

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | Drop zero-token transcript records in ClaudeUsageReader | afafcdc | claude_usage.py, test_claude_usage.py |
| 2 | A verifier stage passes only with goal_met true | 597f141 | reports.py, pipeline.py, 4 test files |

## What changed

- `_parse_line` returns `None` when input, output, cache write and cache read tokens sum to 0. A record with any non-zero count (for example cache read only) is read and priced as before. Four tests: synthetic record dropped with `run_cost_usd(..., {}) == 0.0`, zero record with a real model dropped, cache-read-only record kept, mixed transcript keeps only the priced record.
- `VerifierReport(StageReport)` declares `goal_met: bool` and an after-validator raising `VerdictContradiction` ("outcome ok needs goal_met true on a verifier stage"). `report_model_for` picks it as the base for verifier stages with `produces`. The spec's own `goal_met` field overrides the annotation with the same type, so the `$produces_schema` text is unchanged (tested).
- `local_messages` adds "a verifier stage must produce a required bool field goal_met" for a verifier agent stage without that field; the shipped default pipeline still loads.
- Tests cover: model rejects ok/false and accepts ok/true, fail/false, needs_human/false; a non-verifier stage with a `goal_met` field is unconstrained; five loader rejection shapes; the `code-factory report` CLI exits 1 with the error and writes no `report.json`; the agent poll does not return `Finished` for such a report.json.

## Deviations from Plan

None - plan executed exactly as written. Test fixtures needed small adjustments (verdict artifact named `idea` so the two-stage fixture's consumer resolves; the CLI test seeds a `01-verify_review` run dir), which are test setup only.

## Verification

`make verify`: `1567 passed, 5 deselected in 123.71s (0:02:03)`, exit 0 (ruff, format, mypy strict, import-linter, marker scan, pytest). Both commits also passed the pre-commit hook running `make verify`.

## Debt / ideas filed

None filed in this plan. The malformed-foreign-transcript-line decision is left to plan 03-20 as stated in the plan.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- afafcdc and 597f141 found in git log.
- All modified files present; `class VerifierReport` in reports.py; `goal_met` referenced via `VERIFIER_PASS_FIELD` in pipeline.py.
