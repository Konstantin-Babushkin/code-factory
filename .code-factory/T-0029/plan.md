# T-0029 plan — split the L18 rule checks out of pipeline.py

Spec: `.code-factory/T-0029/spec.md`. Pure move: no logic, message, order or name
changes. One commit at the end (one concern).

Baseline before starting: `uv run pytest tests/test_pipeline.py -q | tail -1` ->
`99 passed`; `uv run lint-imports | tail -1` -> `Contracts: 14 kept, 0 broken.`

## Step 1 — create `src/code_factory/pipeline_rules.py`

Cut these from `src/code_factory/pipeline.py` and paste them verbatim, keeping their
current relative order:

- constants: `BRIEF`, `BUILTIN_PLACEHOLDERS`, `PR_BODY_TEMPLATE`,
  `PR_BODY_PLACEHOLDERS`, `RESERVED_NAMES`, `FIRST_STAGE_MESSAGE` (current lines 33–43;
  `BRIEF` must come before `RESERVED_NAMES`, which uses it)
- `@dataclass(frozen=True) class PipelineProblem` (lines 45–51)
- every function from `stage_problems` (line 116) through `check_pipeline`
  (line 363–372): `stage_problems`, `produces_required_bool`, `local_messages`,
  `default_matches`, `field_name_message`, `values_messages`, `bounds_messages`,
  `default_messages`, `field_messages`, `field_spec_problems`,
  `unseen_consumes_messages`, `target_messages`, `cross_stage_problems`,
  `prompt_messages`, `template_name_of`, `placeholders_of`, `prompt_problems`,
  `gate_field_problems`, `report_model_problems`, `check_pipeline`

Header of the new file (only these imports; drop any that ruff flags as unused):

```python
import keyword
from dataclasses import dataclass
from string import Template

from pydantic import BaseModel

from code_factory.models import FieldSpec, FieldType, GateMode, Pipeline, StageKind, StageSpec
from code_factory.reports import (
    ACCEPTANCE_PASS_FIELD,
    REPORT_RESERVED_FIELDS,
    VERIFIER_PASS_FIELD,
    numeric_field_names,
    report_model_for,
)
```

No `yaml`, `importlib`, `pathlib`, or any other `code_factory` module.

## Step 2 — slim `src/code_factory/pipeline.py`

- Keep: `DEFAULT_PIPELINE_FILE`, `PROMPTS_DIR`, `GATE_NOTE_TEMPLATE`, `PipelineError`,
  `PromptUnreadableError`, `default_pipeline_text`, `stage_label`,
  `problems_from_validation`, `default_stages`, `read_prompt_file`, `read_prompt`,
  `build_pipeline`, `unknown_config_stage_keys`, `resolve_pipeline`,
  `default_pipeline`, `parse_pinned`. Bodies unchanged.
- Add the import (explicit re-export form, so mypy strict `no_implicit_reexport`
  and ruff F401 both accept it):

  ```python
  from code_factory.pipeline_rules import BRIEF as BRIEF
  from code_factory.pipeline_rules import PipelineProblem as PipelineProblem
  from code_factory.pipeline_rules import check_pipeline as check_pipeline
  from code_factory.pipeline_rules import template_name_of
  ```

  (A single parenthesised `from ... import (BRIEF as BRIEF, ...)` is equally fine;
  let `ruff format` / isort settle the layout.)
- Drop imports that are now unused: `keyword`, `dataclass`, `Template`,
  `BaseModel`, the whole `code_factory.reports` import, and the unused `models`
  names (`FieldSpec`, `FieldType`). Keep `FactoryConfig`, `GateMode`, `Pipeline`,
  `PipelineFile`, `StageKind`, `StageSpec`, `ValidationError`, `yaml`, `resources`,
  `Traversable`, `Path`, `Sequence`. Run `uv run ruff check src/code_factory/pipeline.py`
  to confirm.
- Do not touch `tick.py`, `operations.py`, `task_store.py`, `cli.py`,
  `debt_feeder.py`: their imports from `code_factory.pipeline` keep working.

Check after steps 1–2:
- spec checks 1–6 (grep counts, `reexport ok`, `[]`).
- `uv run mypy src` clean.

## Step 3 — fix the one monkeypatch target

`tests/test_pipeline.py`, in `test_pr_body_that_is_not_found_anywhere_is_a_load_error`
(~line 753): change `"code_factory.pipeline.PR_BODY_TEMPLATE"` to
`"code_factory.pipeline_rules.PR_BODY_TEMPLATE"`. `template_name_of` now reads the
global from `pipeline_rules`, so patching the old name would no longer take effect
and the test would fail. Nothing else in the test file changes.

Check: `uv run pytest tests/test_pipeline.py -q | tail -1` -> `99 passed` (spec check 9).

## Step 4 — import-linter contract and purity lists (`pyproject.toml`)

- Add `"code_factory.pipeline_rules",` right after `"code_factory.pipeline",` in the
  `source_modules` of both:
  - "pure core and store make no subprocess or network calls (ARCH-02)"
  - "core modules import neither clients nor process (ARCH-03, P2-D17)"
- Add a new contract after the "health imports no rules, store or client" one:

  ```toml
  [[tool.importlinter.contracts]]
  name = "pipeline_rules imports only models and reports (L18)"
  type = "forbidden"
  source_modules = ["code_factory.pipeline_rules"]
  forbidden_modules = [
      "code_factory.pipeline",
      "code_factory.task_store",
      "code_factory.lifecycle",
      "code_factory.tick",
      "code_factory.stages",
      "code_factory.operations",
      "code_factory.cli",
      "code_factory.clients",
      "code_factory.process",
      "code_factory.render",
      "code_factory.health",
  ]
  ```

  The name must be exactly this string: spec check 7 greps it with ` KEPT` on the
  same line, and it is short enough that lint-imports does not wrap it.
  Do not forbid `code_factory.status`: `models` imports it.

Check: spec check 7 -> the KEPT line and `Contracts: 15 kept, 0 broken.`

## Step 5 — AST allowlist test (`tests/test_architecture.py`)

- Add `pipeline_rules` to the `from code_factory import ...` line (keep it sorted:
  `build_info, daemon, health, lifecycle, pipeline_rules, ports, status`).
- Add the constant next to the other allowlists:

  ```python
  PIPELINE_RULES_IMPORT_ALLOWLIST = {
      "code_factory.models",
      "code_factory.reports",
      "dataclasses",
      "keyword",
      "pydantic",
      "string",
  }
  ```
- Add the test after `test_health_imports_only_models_and_the_standard_library_it_needs`:

  ```python
  def test_pipeline_rules_imports_only_allowlisted_modules() -> None:
      modules = imported_modules(Path(pipeline_rules.__file__).read_text())

      assert modules <= PIPELINE_RULES_IMPORT_ALLOWLIST
      assert "code_factory.models" in modules
  ```

Check: spec check 8 -> `1 passed`.

## Step 6 — docs

- `docs/architecture/overview.md`, module list (~line 41): change the `pipeline`
  bullet to "load the stage pipeline (shipped default or the `factory.yaml`
  override) and parse the task's pinned copy; validation is delegated to
  `pipeline_rules`." Add right after it:
  "- `pipeline_rules`: the pure L18 rule checks behind `check_pipeline`; imports
  only `models` and `reports` (enforced by import-linter and an AST test)."
- Debt item:
  - `git mv docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md docs/tech_debt/resolved/`
  - in the moved file set `Status: resolved` and add under it
    `Resolved in: T-0029 commit "refactor(pipeline): move the L18 rule checks into pipeline_rules"`
    (same style as other resolved items, which name the commit rather than a sha).
  - `docs/tech_debt/INDEX.md`: delete the row under `## Active`, add
    `- [nice] [pipeline.py mixes pipeline loading with the L18 rule checks](resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md)`
    as the first row under `## Resolved`.

Check: spec checks 10, 11, 12.

## Step 7 — gate and commit

- `make verify; echo "exit=$?"` -> `exit=0` (spec check 13). Then rerun spec checks
  1–12 once from the worktree root.
- One commit, Conventional Commits:
  `refactor(pipeline): move the L18 rule checks into pipeline_rules`, body: why
  (loading and rules change for different reasons), what moved, re-exports kept,
  contract + AST test added, debt item resolved. End with the attribution line.

## Rollback

Pure code move with no task-state or git-behavior change: `git revert <commit>`
restores the single module. No data migration.

## Risks

- Forgetting the monkeypatch target -> step 3 test fails loudly (not silently).
- ruff isort may reorder the re-export imports; accept its layout.
- If lint-imports ever wraps the new contract name, check 7 fails; the name is
  53 characters + ` KEPT`, well under the 80-column wrap seen in current output.
