---
quick_id: 261113-ehn
task: T-0029
status: complete
commit: 82b8da1
---

# 261113-ehn — move the L18 rule checks into pipeline_rules (T-0029)

Executed inline by the orchestrator in the task worktree (sequential): the
isolation hook required a nested harness worktree, which forks from origin/HEAD
instead of the task branch.

## Task 1 — split (red, then green)
- RED: `pytest tests/test_architecture.py -k pipeline_rules` -> collection error
  (no module); `pytest tests/test_pipeline.py -k pr_body_that_is_not_found` -> 1 failed.
- `src/code_factory/pipeline_rules.py` built from 8011a7d lines 33-53 + 116-372
  byte-for-byte under a new import header; `pipeline.py` keeps 30-32, 52-115,
  375-447 and imports `BRIEF as BRIEF`, `PipelineProblem as PipelineProblem`,
  `check_pipeline as check_pipeline`, `template_name_of` from pipeline_rules.
- Verbatim diffs vs 8011a7d: both empty (`verbatim-ok`). ruff: 1 import-order fix.
- GREEN: AC-8 `1 passed`, AC-9 `99 passed`, mypy `Success: no issues found in 121 source files`.

## Task 2 — guardrails and docs
- Baseline `Contracts: 14 kept, 0 broken.`; after: `Contracts: 15 kept, 0 broken.`
  and `pipeline_rules imports only models and reports (L18) KEPT`.
- pipeline_rules added to ARCH-02 and ARCH-03/P2-D17 source lists (2 occurrences).
- overview.md: `pipeline` bullet narrowed, `pipeline_rules` bullet added.
- Debt item git-mv'd to resolved/, `Status: resolved` + `Resolved in:` line; INDEX row moved.

## Task 3 — gate and commit
- `make verify` -> exit=0; `2439 passed, 6 deselected`; no flake hit.
- staged-set-ok; single commit 82b8da1
  `refactor(pipeline): move the L18 rule checks into pipeline_rules`.
- AC-1..AC-12 re-run after commit: all as expected.

## Rollback
`git revert 82b8da1` restores the single module. No task state, git behavior or
data format change; no log line (no runtime decision branch changed).

## Filed items
None. Only debt touched: resolved
docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md.
