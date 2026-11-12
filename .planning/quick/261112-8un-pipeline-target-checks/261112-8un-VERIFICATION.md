---
phase: quick-261112-8un
verified: 2026-11-12
status: passed
score: 7/7
---

# Quick 261112-8un Verification (commit f4ddce5)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Forward on_fail/on_reject reports `<label> names later stage <t>` | VERIFIED | Spec check 1 SAME; `target_messages` in pipeline.py returns it when `stage_index[target] > index` |
| 2 | Unknown target keeps only `names unknown stage` | VERIFIED | `target_messages` returns early on unknown; existing unknown-stage rows pass (97 passed in tests/test_pipeline.py) |
| 3 | `gate: none` + on_reject reports `on_reject <t> is only valid with gate human or auto` | VERIFIED | Spec check 2 SAME; rule in `local_messages` |
| 4 | Self/earlier targets and on_reject on human/auto pass; default pipeline clean | VERIFIED | Spec checks 3 and 4 SAME; `test_self_and_earlier_targets_pass` added |
| 5 | RULE_ROWS ids `on_fail names a later stage`, `on_reject on a gate none stage` pass | VERIFIED | Spec check 5 prints `2`; unknown-stage on_reject row got `gate=HUMAN` per spec |
| 6 | Debt item resolved, moved, INDEX row moved | VERIFIED | Spec check 6 prints `1` then `GONE`; diff shows rename (Status resolved + `Resolved in:`) and INDEX row moved to top of Resolved |
| 7 | `make verify` exit 0 | VERIFIED (not rerun) | Reported by caller: "2273 passed, 6 deselected", exit 0 on this tree |

## Scope and style review of `git show f4ddce5`

- Touches only pipeline.py, tests/test_pipeline.py, the debt file (renamed), and docs/tech_debt/INDEX.md. This matches the plan's `files_modified`. No lifecycle.py or tick.py change.
- No added comments or docstrings. New function has explicit types, one concern.
- `setdefault` keeps the first index for duplicate stage names, which is consistent with the plan ("name -> first index").
- Commit message follows Conventional Commits.

## Gaps

None.
