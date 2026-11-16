# T-0029 — split the L18 rule checks out of pipeline.py

## Goal

`src/code_factory/pipeline.py` (447 lines) does two jobs: it loads pipelines
(reads the shipped default yaml, the `factory.yaml` override, prompt files, parses
the pinned copy) and it holds ~260 lines of pure rule functions behind
`check_pipeline`. Move the pure rules into a new module
`src/code_factory/pipeline_rules.py` that imports no `code_factory` module except
`code_factory.models` and `code_factory.reports`. `pipeline.py` keeps loading and
calls the rules. Behavior is unchanged: the same pipelines load, the same bad
pipelines fail with the same messages, in the same order.

## What moves to `pipeline_rules.py`

Moved verbatim (no renames, no logic edits):

- `PipelineProblem` (dataclass; the rules return it, so it must live with them)
- constants: `BRIEF`, `BUILTIN_PLACEHOLDERS`, `PR_BODY_TEMPLATE`,
  `PR_BODY_PLACEHOLDERS`, `RESERVED_NAMES`, `FIRST_STAGE_MESSAGE`
- functions: `stage_problems`, `produces_required_bool`, `local_messages`,
  `default_matches`, `field_name_message`, `values_messages`, `bounds_messages`,
  `default_messages`, `field_messages`, `field_spec_problems`,
  `unseen_consumes_messages`, `target_messages`, `cross_stage_problems`,
  `prompt_messages`, `template_name_of`, `placeholders_of`, `prompt_problems`,
  `gate_field_problems`, `report_model_problems`, `check_pipeline`

Allowed imports in `pipeline_rules.py`: stdlib (`keyword`, `dataclasses`,
`string`), `pydantic.BaseModel`, `code_factory.models`, `code_factory.reports`.
No `yaml`, `importlib.resources`, `pathlib`.

## What stays in `pipeline.py`

`DEFAULT_PIPELINE_FILE`, `PROMPTS_DIR`, `GATE_NOTE_TEMPLATE`, `PipelineError`,
`PromptUnreadableError`, `default_pipeline_text`, `stage_label`,
`problems_from_validation`, `default_stages`, `read_prompt_file`, `read_prompt`,
`build_pipeline`, `unknown_config_stage_keys`, `resolve_pipeline`,
`default_pipeline`, `parse_pinned`.

`pipeline.py` imports from `pipeline_rules` what it uses (`PipelineProblem`,
`check_pipeline`, `template_name_of`) and re-exports `check_pipeline`,
`PipelineProblem` and `BRIEF` so existing imports keep working
(`tick.py` imports `BRIEF` from `pipeline`; `tests/test_pipeline.py` imports
`check_pipeline`). Under mypy strict (no implicit re-export) use the
`import X as X` form or `__all__`; either is fine. Existing importers are not
rewritten.

## Guardrails added in the same change

- import-linter contract in `pyproject.toml`, `type = "forbidden"`, named exactly
  `pipeline_rules imports only models and reports (L18)`, source
  `code_factory.pipeline_rules`, forbidding every other `code_factory` module that
  is not `models`, `reports`, or `status` (models imports status transitively),
  at least: `pipeline`, `task_store`, `lifecycle`, `tick`, `stages`, `operations`,
  `cli`, `clients`, `process`, `render`, `health`.
- add `code_factory.pipeline_rules` to the source lists of the two existing
  core-purity contracts (ARCH-02 "pure core and store make no subprocess or
  network calls" and ARCH-03/P2-D17 "core modules import neither clients nor
  process").
- AST allowlist test in `tests/test_architecture.py` named
  `test_pipeline_rules_imports_only_allowlisted_modules`, same pattern as the
  existing lifecycle/health tests: imported modules ⊆
  `{"keyword", "dataclasses", "string", "pydantic", "code_factory.models", "code_factory.reports"}`
  and `"code_factory.models"` is in them.

## Test changes

- `tests/test_pipeline.py::test_pr_body_that_is_not_found_anywhere_is_a_load_error`
  monkeypatches `code_factory.pipeline.PR_BODY_TEMPLATE`. After the move,
  `template_name_of` reads the constant from `pipeline_rules`, so the patch target
  becomes `code_factory.pipeline_rules.PR_BODY_TEMPLATE`. Only that string changes.
- No other test is moved, renamed, or deleted. Test count in
  `tests/test_pipeline.py` stays 99.

## Docs and debt

- `docs/architecture/overview.md` module list: add a `pipeline_rules` bullet next
  to `pipeline` (pure L18 rule checks; imports only `models` and `reports`), and
  narrow the `pipeline` bullet to loading.
- Debt item: `git mv docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md docs/tech_debt/resolved/`,
  set `Status: resolved`, add a `Resolved in:` line (commit sha or "this
  commit" plus branch, as other resolved items do), and move its row in
  `docs/tech_debt/INDEX.md` from Active to Resolved with the link pointing at
  `resolved/`. Same commit as the code move.

## Non-goals

- No change to any rule's logic, message text, or problem ordering.
- No renames of functions or constants; no new rules.
- No change to importers other than the one monkeypatch target; no splitting of
  `tests/test_pipeline.py` into a rules test file.
- No change to `PipelineError`, loading, prompt resolution or pin parsing.
- No decision-log entry (structure-only refactor inside L18).

## Acceptance checks

1. `grep -E '^(from|import) ' src/code_factory/pipeline_rules.py | grep -o 'code_factory\.[a-z_]*' | sort -u` -> expected: exactly two lines, `code_factory.models` and `code_factory.reports`.
2. `grep -cE '^def (local_messages|field_spec_problems|cross_stage_problems|prompt_problems|report_model_problems|check_pipeline|template_name_of)\(' src/code_factory/pipeline.py src/code_factory/pipeline_rules.py` -> expected: `src/code_factory/pipeline.py:0` and `src/code_factory/pipeline_rules.py:7`.
3. `grep -cE '^(RESERVED_NAMES|BUILTIN_PLACEHOLDERS|PR_BODY_TEMPLATE|BRIEF) = |^class PipelineProblem' src/code_factory/pipeline.py src/code_factory/pipeline_rules.py` -> expected: `src/code_factory/pipeline.py:0` and `src/code_factory/pipeline_rules.py:5`.
4. `grep -cE '^def (build_pipeline|resolve_pipeline|parse_pinned|default_stages|read_prompt)\(' src/code_factory/pipeline.py` -> expected: `5`.
5. `uv run python -c "from code_factory import pipeline, pipeline_rules as r; assert pipeline.check_pipeline is r.check_pipeline and pipeline.PipelineProblem is r.PipelineProblem and pipeline.BRIEF is r.BRIEF; print('reexport ok')"` -> expected: prints `reexport ok`, exit 0.
6. `uv run python -c "from code_factory.pipeline import default_pipeline, check_pipeline; print(check_pipeline(default_pipeline()))"` -> expected: prints `[]`.
7. `uv run lint-imports | grep -F 'pipeline_rules imports only models and reports (L18) KEPT'` -> expected: one matching line; and `uv run lint-imports | grep '^Contracts:'` -> expected: `Contracts: 15 kept, 0 broken.`
8. `uv run pytest tests/test_architecture.py -q -k pipeline_rules 2>&1 | tail -1` -> expected: starts with `1 passed`.
9. `uv run pytest tests/test_pipeline.py -q 2>&1 | tail -1` -> expected: starts with `99 passed`, no `failed`.
10. `test -f docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md && test ! -e docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md && grep '^Status:' docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md` -> expected: prints `Status: resolved`, exit 0.
11. `grep 'pipeline-module-mixes-loading-and-rules' docs/tech_debt/INDEX.md` -> expected: exactly one line, containing `resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md`.
12. `grep -c 'pipeline_rules' docs/architecture/overview.md` -> expected: a number ≥ 1.
13. `make verify; echo "exit=$?"` -> expected: last line `exit=0`; pytest summary shows `passed` and no `failed`.

## Open questions

None.
