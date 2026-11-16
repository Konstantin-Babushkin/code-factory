---
phase: quick-261113-ehn
verified: 2026-11-13T00:00:00Z
status: passed
score: 9/9 must-haves verified
behavior_unverified: 0
overrides_applied: 0
---

# Quick 261113-ehn (T-0029): Move L18 rule checks into pipeline_rules - Verification

**Goal:** move the pure L18 rule checks from `src/code_factory/pipeline.py` into a new `src/code_factory/pipeline_rules.py` (pure code move, behavior unchanged), committed as 82b8da1.
**Status:** passed
**Re-verification:** No, initial verification.

## Commit 82b8da1

Checked with `git show --name-status --no-renames`. It holds exactly 9 paths:

- M `docs/architecture/overview.md`
- M `docs/tech_debt/INDEX.md`
- D `docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md`
- A `docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md`
- M `pyproject.toml`
- M `src/code_factory/pipeline.py`
- A `src/code_factory/pipeline_rules.py`
- M `tests/test_architecture.py`
- M `tests/test_pipeline.py`

HEAD is 82b8da1. `git diff HEAD` shows no tracked changes. The only untracked paths are `.code-factory/T-0029/` and the `.planning/quick/...` task directory.

## Verbatim move (8011a7d vs 82b8da1)

I did a multiset line comparison of the old `pipeline.py` against the new `pipeline.py` plus `pipeline_rules.py`:

- Every line of the old file appears in a new file, except the import header lines that had to be re-split:
  - `from pydantic import BaseModel, ValidationError`
  - the `FieldSpec,` and `FieldType,` lines inside the old multi-line `code_factory.models` import
- Every new line is present in the old file, except the following:
  - In `pipeline_rules.py`: `from pydantic import BaseModel` and the one-line `code_factory.models` import.
  - In `pipeline.py`: `from pydantic import ValidationError`, three `from code_factory.pipeline_rules import X as X` re-exports (`BRIEF`, `PipelineProblem`, `check_pipeline`) and `from code_factory.pipeline_rules import template_name_of`.
- No function body, constant or message text changed.
- The added lines in the `pipeline.py` diff are only the 5 import lines above, so the loaders are untouched.
- The `tests/test_pipeline.py` diff is a single line: the monkeypatch target string became `code_factory.pipeline_rules.PR_BODY_TEMPLATE`.

## Acceptance checks (run by the verifier)

| # | Check | Result | Status |
|---|-------|--------|--------|
| 1 | `code_factory` imports in `pipeline_rules` | `code_factory.models`, `code_factory.reports` only | PASS |
| 2 | 7 rule defs: `pipeline.py` / `pipeline_rules.py` | 0 / 7 | PASS |
| 3 | Constants and `PipelineProblem`: `pipeline.py` / `pipeline_rules.py` | 0 / 5 | PASS |
| 4 | 5 loader defs in `pipeline.py` | 5 | PASS |
| 5 | Re-export identity | `reexport ok` | PASS |
| 6 | `check_pipeline(default_pipeline())` | `[]` | PASS |
| 7 | `lint-imports` | `pipeline_rules imports only models and reports (L18) KEPT`; `Contracts: 15 kept, 0 broken.` | PASS |
| 8 | `pytest tests/test_architecture.py -k pipeline_rules` | `1 passed, 21 deselected` | PASS |
| 9 | `pytest tests/test_pipeline.py` | `99 passed` | PASS |
| 10 | Debt item location and status | resolved file exists, active file gone, `Status: resolved` | PASS |
| 11 | `INDEX.md` row | one line, links to `resolved/...`, under `## Resolved` (removed from Active) | PASS |
| 12 | `grep -c pipeline_rules overview.md` | 2 (new bullet plus narrowed `pipeline` bullet) | PASS |
| 13 | Full `make verify` | Not re-run, as permitted. The component checks below were run instead. | PARTIAL, see below |

Check 13 component commands, all run by the verifier:

- `uv run ruff check`: all checks passed.
- `uv run ruff format --check`: 413 files already formatted.
- `uv run mypy`: no issues in 121 source files.
- `uv run lint-imports`: 15 kept, 0 broken.
- `uv run pytest tests/test_pipeline.py tests/test_architecture.py -q`: 121 passed.

## Guardrails

- `pyproject.toml` has a `forbidden` contract named exactly `pipeline_rules imports only models and reports (L18)`. Its source is `code_factory.pipeline_rules`. It forbids `pipeline`, `task_store`, `lifecycle`, `tick`, `stages`, `operations`, `cli`, `clients`, `process`, `render` and `health`.
- `code_factory.pipeline_rules` was added to two existing contract source lists (two added lines in the diff). This is consistent with the 15-contract count.
- `test_pipeline_rules_imports_only_allowlisted_modules` exists in `tests/test_architecture.py` with the specified allowlist. It also asserts that `code_factory.models` is imported.

## Observations (non-blocking)

- The commit trailer reads `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. The session attribution reminder names Sonnet 5.5. The plan only requires a Co-Authored-By line, so this is cosmetic.
- The `Resolved in:` line cites the commit message rather than the sha. The spec allows "commit sha or 'this commit'". A literal sha cannot be self-referenced in the same commit.
- The full `make verify` (check 13) was not re-run by the verifier, as the task allowed. All its components that matter for this change (lint, format, mypy, import-linter, targeted pytest) pass.

## Gaps

None.
