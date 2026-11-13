---
phase: quick-261113-ehn
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/code_factory/pipeline_rules.py
  - src/code_factory/pipeline.py
  - tests/test_architecture.py
  - tests/test_pipeline.py
  - pyproject.toml
  - docs/architecture/overview.md
  - docs/tech_debt/INDEX.md
  - docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md
files_deleted:
  - docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md
autonomous: true
requirements:
  - T-0029

estimate:
  tokens: 45000
  raw_tokens: 45000
  tasks: 3
  confidence: low

must_haves:
  truths:
    - "src/code_factory/pipeline_rules.py imports no code_factory module except code_factory.models and code_factory.reports (AC-1)"
    - "the 20 rule functions, the 6 constants and PipelineProblem exist only in pipeline_rules.py and are byte-identical to their pre-move text at 8011a7d (AC-2, AC-3, rules verbatim diff is empty)"
    - "pipeline.py keeps the loaders (build_pipeline, resolve_pipeline, parse_pinned, default_stages, read_prompt and the rest) byte-identical to 8011a7d (AC-4, loader verbatim diff is empty)"
    - "existing importers keep working: pipeline.check_pipeline, pipeline.PipelineProblem and pipeline.BRIEF are the same objects as in pipeline_rules (AC-5 prints reexport ok)"
    - "the shipped default pipeline loads with no problems (AC-6 prints []) and tests/test_pipeline.py still reports 99 passed with only the monkeypatch target string changed (AC-9)"
    - "lint-imports reports the contract `pipeline_rules imports only models and reports (L18)` KEPT and `Contracts: 15 kept, 0 broken.`; pipeline_rules is in the ARCH-02 and ARCH-03/P2-D17 source lists (AC-7)"
    - "test_pipeline_rules_imports_only_allowlisted_modules passes (AC-8)"
    - "the debt item is Status: resolved under docs/tech_debt/resolved/, gone from active/, its INDEX row points at resolved/, and overview.md lists pipeline_rules (AC-10, AC-11, AC-12)"
    - "make verify exits 0 and exactly one commit `refactor(pipeline): move the L18 rule checks into pipeline_rules` holds all 9 paths, ending with the Co-Authored-By line (AC-13)"
  artifacts:
    - path: "src/code_factory/pipeline_rules.py"
      provides: "the pure L18 rule checks behind check_pipeline"
      exports: ["check_pipeline", "PipelineProblem", "template_name_of", "BRIEF", "PR_BODY_TEMPLATE", "RESERVED_NAMES", "BUILTIN_PLACEHOLDERS"]
      contains: "def check_pipeline("
    - path: "src/code_factory/pipeline.py"
      provides: "pipeline loading, prompt resolution and pin parsing; re-exports check_pipeline, PipelineProblem, BRIEF"
      contains: "from code_factory.pipeline_rules import"
    - path: "tests/test_architecture.py"
      provides: "AST import allowlist test for pipeline_rules"
      contains: "def test_pipeline_rules_imports_only_allowlisted_modules"
    - path: "tests/test_pipeline.py"
      provides: "monkeypatch retargeted at the module that now owns PR_BODY_TEMPLATE"
      contains: "code_factory.pipeline_rules.PR_BODY_TEMPLATE"
    - path: "pyproject.toml"
      provides: "forbidden contract for pipeline_rules plus membership in the two core-purity contracts"
      contains: 'name = "pipeline_rules imports only models and reports (L18)"'
    - path: "docs/architecture/overview.md"
      provides: "module list names pipeline_rules and narrows pipeline to loading"
      contains: "`pipeline_rules`"
    - path: "docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md"
      provides: "resolved debt record"
      contains: "Status: resolved"
    - path: "docs/tech_debt/INDEX.md"
      provides: "debt row moved from Active to Resolved"
      contains: "resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md"
  key_links:
    - from: "src/code_factory/pipeline.py"
      to: "src/code_factory/pipeline_rules.py"
      via: "build_pipeline and parse_pinned call check_pipeline; build_pipeline calls template_name_of; problems are PipelineProblem"
      pattern: "from code_factory\\.pipeline_rules import"
    - from: "src/code_factory/tick.py"
      to: "src/code_factory/pipeline.py"
      via: "explicit re-export of BRIEF (mypy strict no_implicit_reexport)"
      pattern: "from code_factory\\.pipeline import BRIEF"
    - from: "tests/test_pipeline.py"
      to: "src/code_factory/pipeline_rules.py"
      via: "monkeypatch of PR_BODY_TEMPLATE, read as a module global by template_name_of"
      pattern: "code_factory\\.pipeline_rules\\.PR_BODY_TEMPLATE"
    - from: "pyproject.toml"
      to: "src/code_factory/pipeline_rules.py"
      via: "import-linter forbidden contract with source_modules code_factory.pipeline_rules"
      pattern: "source_modules = \\[\"code_factory\\.pipeline_rules\"\\]"
    - from: "docs/tech_debt/INDEX.md"
      to: "docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md"
      via: "first row under ## Resolved"
      pattern: "\\(resolved/2026-11-09-pipeline-module-mixes-loading-and-rules\\.md\\)"
---

<objective>
Split `src/code_factory/pipeline.py` in two. The pure L18 rule checks behind `check_pipeline` move verbatim into a new `src/code_factory/pipeline_rules.py`, which imports only `code_factory.models` and `code_factory.reports`. `pipeline.py` keeps loading, calls the rules, and re-exports `check_pipeline`, `PipelineProblem` and `BRIEF`, so no importer changes.

Purpose: loading and rules change for different reasons, and the rules are the part covered by table tests. This resolves debt item `docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md`. Nothing changes in behavior: the same pipelines load, and the same bad pipelines fail with the same messages in the same order.

Output: the new module, a slimmer `pipeline.py`, one retargeted monkeypatch, an import-linter contract plus an AST allowlist test, updated docs and debt records. Everything lands in ONE commit made by Task 3.

Sources of truth, all locked: `.code-factory/T-0029/spec.md` (APPROVED; its 13 acceptance checks AC-1..AC-13 are the must_haves) and `.code-factory/T-0029/plan.md` (APPROVED, human-reviewed; Steps 1-7). There is no CONTEXT.md and there are no D-NN ids, so tasks cite the spec's AC numbers and the approved plan's Step numbers. Spec non-goals are out of scope: no logic, message or order edits, no renames, no new rules, no importer edits other than the one monkeypatch, no split of tests/test_pipeline.py, no decision-log entry.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@docs/CODING_VALUES.md
@.code-factory/T-0029/spec.md
@.code-factory/T-0029/plan.md
@src/code_factory/pipeline.py

<interfaces>
Base commit with the pre-move text: 8011a7d909bff7e9dff0f07fdb62961a45d8139a (referred to as 8011a7d below). Gates read the old file through `git show 8011a7d:src/code_factory/pipeline.py`. They stay valid even if planning-doc commits land on the branch first.

Line map of src/code_factory/pipeline.py at 8011a7d (447 lines, verified):
- 1-28 imports; 29 blank
- 30-32 DEFAULT_PIPELINE_FILE, PROMPTS_DIR, GATE_NOTE_TEMPLATE (STAY)
- 33-51 BRIEF, BUILTIN_PLACEHOLDERS, PR_BODY_TEMPLATE, PR_BODY_PLACEHOLDERS, RESERVED_NAMES, FIRST_STAGE_MESSAGE, then the frozen dataclass PipelineProblem (MOVE); 52-53 blank
- 54-113 PipelineError, PromptUnreadableError, default_pipeline_text, stage_label, problems_from_validation, default_stages, read_prompt_file, read_prompt (STAY); 114-115 blank
- 116-372 stage_problems through the end of check_pipeline (MOVE); 373-374 blank
- 375-447 build_pipeline, unknown_config_stage_keys, resolve_pipeline, default_pipeline, parse_pinned (STAY)

The remaining loader code uses exactly three moved names: PipelineProblem, check_pipeline and template_name_of. They are used by build_pipeline, problems_from_validation, unknown_config_stage_keys and parse_pinned.

Importers of code_factory.pipeline that must keep working unedited: src/code_factory/tick.py (BRIEF), src/code_factory/cli.py, src/code_factory/task_store.py, src/code_factory/operations.py, src/code_factory/debt_feeder.py, and tests/test_pipeline.py (check_pipeline and loaders). The only string-path patch of a moved name in the repo is tests/test_pipeline.py line 753.

Import chain of the new module: pipeline_rules -> reports -> models -> status. None of these is in the new contract's forbidden list, so the contract holds on arrival (verified from the import lines of reports.py, models.py and status.py).

Dry-run on a simulated split (planner, scratch copy):
- Both verbatim diffs are empty.
- AC-1 gives exactly code_factory.models and code_factory.reports.
- AC-2 and AC-3 give 0 for pipeline.py and 7 and 5 for pipeline_rules.py.
- The approved import headers produce no unused-import findings; ruff reports only I001 import order, which `ruff check --fix` settles.
</interfaces>
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: End-to-end split, red first: the loader calls the rules in pipeline_rules, old imports intact</name>
  <files>src/code_factory/pipeline_rules.py, src/code_factory/pipeline.py, tests/test_architecture.py, tests/test_pipeline.py</files>
  <read_first>
    - .code-factory/T-0029/plan.md Steps 1, 2, 3, 5 (exact import header, re-export lines, allowlist constant and test body)
    - src/code_factory/pipeline.py (whole file, once)
    - tests/test_architecture.py lines 1-100 (import line, the *_IMPORT_ALLOWLIST constants, imported_modules, test_health_imports_only_models_and_the_standard_library_it_needs)
    - tests/test_pipeline.py lines 745-760 (test_pr_body_that_is_not_found_anywhere_is_a_load_error)
  </read_first>
  <behavior>
    - test_pipeline_rules_imports_only_allowlisted_modules: the import set of pipeline_rules.py is a subset of {code_factory.models, code_factory.reports, dataclasses, keyword, pydantic, string}, and code_factory.models is in it.
    - test_pr_body_that_is_not_found_anywhere_is_a_load_error, with the patch now on code_factory.pipeline_rules.PR_BODY_TEMPLATE set to gone.md: default_pipeline() raises PipelineError matching "gone.md not found in templates/ or shipped prompts".
    - pipeline.check_pipeline is pipeline_rules.check_pipeline. The same identity holds for PipelineProblem and BRIEF.
    - check_pipeline(default_pipeline()) == [].
    - All 99 tests in tests/test_pipeline.py pass unchanged: same messages, same order.
  </behavior>
  <action>
RED first (approved plan Steps 5 and 3, spec "Guardrails" and "Test changes"). Make these changes in the working tree and do NOT commit. The whole change is a single commit (Task 3), and the pre-commit hook runs make verify, which a red tree cannot pass.

(a) Edit tests/test_architecture.py:
- Add pipeline_rules to the `from code_factory import ...` line, keeping it sorted: build_info, daemon, health, lifecycle, pipeline_rules, ports, status.
- Add the constant PIPELINE_RULES_IMPORT_ALLOWLIST next to HEALTH_IMPORT_ALLOWLIST. It is a set of six strings: "code_factory.models", "code_factory.reports", "dataclasses", "keyword", "pydantic", "string".
- Add test_pipeline_rules_imports_only_allowlisted_modules directly after test_health_imports_only_models_and_the_standard_library_it_needs, mirroring it. It reads Path(pipeline_rules.__file__) through imported_modules, asserts the result is a subset of PIPELINE_RULES_IMPORT_ALLOWLIST, and asserts "code_factory.models" is in it.
- The exact text is in .code-factory/T-0029/plan.md Step 5.

(b) Edit tests/test_pipeline.py line 753: change the monkeypatch target string from code_factory.pipeline.PR_BODY_TEMPLATE to code_factory.pipeline_rules.PR_BODY_TEMPLATE. Nothing else in that file changes. The reason: template_name_of reads the module global from pipeline_rules after the move, so a patch on the old name would no longer take effect.

(c) Run `uv run pytest tests/test_architecture.py -q -k pipeline_rules` and `uv run pytest tests/test_pipeline.py -q -k pr_body_that_is_not_found`. Confirm both are red (ImportError or ModuleNotFoundError for pipeline_rules). Record this in the SUMMARY.

GREEN (approved plan Steps 1 and 2, spec "What moves" and "What stays"):

(d) Create src/code_factory/pipeline_rules.py:
- Imports first, exactly as in approved plan Step 1:
  - keyword
  - dataclass from dataclasses
  - Template from string
  - BaseModel from pydantic
  - FieldSpec, FieldType, GateMode, Pipeline, StageKind, StageSpec from code_factory.models
  - ACCEPTANCE_PASS_FIELD, REPORT_RESERVED_FIELDS, VERIFIER_PASS_FIELD, numeric_field_names, report_model_for from code_factory.reports
- Then two blank lines, then 8011a7d lines 33-53, then 8011a7d lines 116-372, pasted byte-for-byte in their current relative order. BRIEF must stay before RESERVED_NAMES, which uses it.
- Extract mechanically from `git show 8011a7d:src/code_factory/pipeline.py` with those sed line ranges rather than retyping.
- No yaml, importlib, pathlib or other code_factory module. No renames, no logic or message edits, no docstrings or comments.

(e) Slim src/code_factory/pipeline.py:
- Delete lines 33-51 (keep blank lines 52-53) and lines 116-374. Every remaining line stays byte-identical.
- Imports:
  - Drop keyword, dataclass, Template and BaseModel. Keep ValidationError from pydantic.
  - Drop FieldSpec and FieldType from the models import, and drop the whole code_factory.reports import.
  - Keep FactoryConfig, GateMode, Pipeline, PipelineFile, StageKind, StageSpec, yaml, resources, Traversable, Path and Sequence.
  - Add the imports from code_factory.pipeline_rules: BRIEF, PipelineProblem and check_pipeline in the explicit re-export form `X as X`, plus template_name_of plain (approved plan Step 2).
- Why the re-export form: mypy strict has no implicit re-export, and tick.py imports BRIEF from pipeline while tests/test_pipeline.py imports check_pipeline from it.
- Do not edit tick.py, operations.py, task_store.py, cli.py or debt_feeder.py.

(f) Run `uv run ruff check --fix src/code_factory/pipeline_rules.py src/code_factory/pipeline.py`, then `uv run ruff format src/code_factory/pipeline_rules.py src/code_factory/pipeline.py`. Accept ruff's import layout. The planner dry-run showed only an I001 import-order fix and no unused imports. If ruff does flag an unused name, drop it (approved plan Step 1).

Re-run the two red commands from (c). Both must now pass. This is the end-to-end proof that the loader goes through the rules module.
  </action>
  <verify>
    <automated>diff <(git show 8011a7d:src/code_factory/pipeline.py | sed -n '33,53p;116,372p') <(sed -n '/^BRIEF = /,$p' src/code_factory/pipeline_rules.py) && diff <(git show 8011a7d:src/code_factory/pipeline.py | sed -n '30,32p;52,115p;375,447p') <(sed -n '/^DEFAULT_PIPELINE_FILE = /,$p' src/code_factory/pipeline.py) && echo verbatim-ok && grep -E '^(from|import) ' src/code_factory/pipeline_rules.py | grep -o 'code_factory\.[a-z_]*' | sort -u && grep -cE '^def (local_messages|field_spec_problems|cross_stage_problems|prompt_problems|report_model_problems|check_pipeline|template_name_of)\(' src/code_factory/pipeline.py src/code_factory/pipeline_rules.py; grep -cE '^(RESERVED_NAMES|BUILTIN_PLACEHOLDERS|PR_BODY_TEMPLATE|BRIEF) = |^class PipelineProblem' src/code_factory/pipeline.py src/code_factory/pipeline_rules.py; grep -cE '^def (build_pipeline|resolve_pipeline|parse_pinned|default_stages|read_prompt)\(' src/code_factory/pipeline.py; uv run python -c "from code_factory import pipeline, pipeline_rules as r; assert pipeline.check_pipeline is r.check_pipeline and pipeline.PipelineProblem is r.PipelineProblem and pipeline.BRIEF is r.BRIEF; print('reexport ok')" && uv run python -c "from code_factory.pipeline import default_pipeline, check_pipeline; print(check_pipeline(default_pipeline()))" && git diff --numstat tests/test_pipeline.py && uv run mypy && uv run pytest tests/test_architecture.py -q -k pipeline_rules 2>&1 | tail -1 && uv run pytest tests/test_pipeline.py -q 2>&1 | tail -1</automated>
  </verify>
  <done>
Expected output, in order:
- `verbatim-ok`. Both diffs are empty: the rules and the loader are byte-identical to 8011a7d.
- AC-1: exactly two lines, code_factory.models and code_factory.reports.
- AC-2: `src/code_factory/pipeline.py:0` and `src/code_factory/pipeline_rules.py:7`.
- AC-3: `src/code_factory/pipeline.py:0` and `src/code_factory/pipeline_rules.py:5`.
- AC-4: `5`.
- AC-5: `reexport ok`.
- AC-6: `[]`.
- numstat: `1	1	tests/test_pipeline.py`.
- mypy: Success with no issues.
- AC-8: starts with `1 passed`.
- AC-9: starts with `99 passed`, no `failed`.

Before GREEN, the red runs from step (c) failed, and that is recorded in the SUMMARY. Nothing is committed.

Baselines at 8011a7d, so you know which gates prove the deliverable and which only guard against regressions:
- AC-1, AC-2, AC-3, AC-5 and AC-8 fail at HEAD (no module; `21 deselected`).
- AC-4 (`5`), AC-6 (`[]`) and AC-9 (`99 passed`) already pass at HEAD on purpose. They guard the "behavior unchanged" requirement.
  </done>
</task>

<task type="auto">
  <name>Task 2: Guardrails, docs and debt record: import-linter contract and purity lists, overview bullets, debt item resolved</name>
  <files>pyproject.toml, docs/architecture/overview.md, docs/tech_debt/INDEX.md, docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md, docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md</files>
  <read_first>
    - .code-factory/T-0029/plan.md Steps 4 and 6 (exact TOML contract block, exact bullet text, exact INDEX row)
    - pyproject.toml lines 83-200 (the [tool.importlinter] section through the health contract)
    - docs/architecture/overview.md lines 30-45 (module list)
    - docs/tech_debt/INDEX.md (the Active row for this item and the `## Resolved` heading, currently line 75)
    - docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md
  </read_first>
  <action>
Baseline first (AC-7 red). `uv run lint-imports | grep '^Contracts:'` must print `Contracts: 14 kept, 0 broken.`, and grepping the lint-imports output for the new contract name must find nothing. Record both in the SUMMARY.

(a) Purity lists in pyproject.toml (approved plan Step 4, spec "Guardrails"):
- Add the line `"code_factory.pipeline_rules",` (4-space indent, trailing comma) directly after `"code_factory.pipeline",`.
- Do this only in the source_modules of exactly two contracts: "pure core and store make no subprocess or network calls (ARCH-02)" and "core modules import neither clients nor process (ARCH-03, P2-D17)".
- Trap: the line `"code_factory.pipeline",` appears in 6 lists in pyproject.toml. The other 4 are forbidden_modules lists of other contracts. Make two targeted edits, not a replace-all. The gate requires exactly 2 indented occurrences.

(b) New contract in pyproject.toml, placed directly after the "health imports no rules, store or client (L18, ROADMAP SC6)" contract:
- A `[[tool.importlinter.contracts]]` table, with the name set to exactly `pipeline_rules imports only models and reports (L18)`.
- type "forbidden".
- `source_modules = ["code_factory.pipeline_rules"]`, written on one line.
- forbidden_modules lists these 11 modules in this order, each with the code_factory. prefix: pipeline, task_store, lifecycle, tick, stages, operations, cli, clients, process, render, health.
- Do not forbid code_factory.status (models imports it), code_factory.models or code_factory.reports.
- The exact block is in the approved plan Step 4. The name must match exactly because AC-7 greps it followed by ` KEPT`. At 53 characters it prints on one line; longer names wrap in lint-imports output.

(c) docs/architecture/overview.md module list (~line 41, approved plan Step 6, spec "Docs and debt"):
- Replace the current two-line `pipeline` bullet with: "- `pipeline`: load the stage pipeline (shipped default or the `factory.yaml` override) and parse the task's pinned copy; validation is delegated to `pipeline_rules`."
- Directly after it, add: "- `pipeline_rules`: the pure L18 rule checks behind `check_pipeline`; imports only `models` and `reports` (enforced by import-linter and an AST test)."
- Wrap continuation lines with a two-space indent at about 80 columns, like the neighboring bullets.

(d) Debt item (spec "Docs and debt", CLAUDE.md "On fixing debt"):
- Run `git mv docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md docs/tech_debt/resolved/`.
- In the moved file, change `Status: active` to `Status: resolved`, and directly below it add the line `Resolved in: T-0029 commit "refactor(pipeline): move the L18 rule checks into pipeline_rules"`. Other resolved items use the same style: they name the commit subject because the sha does not exist until the commit is made.
- Leave Severity, Effort, Date, Source, Related files and the body unchanged.

(e) docs/tech_debt/INDEX.md:
- Delete this item's row under `## Active`.
- Insert `- [nice] [pipeline.py mixes pipeline loading with the L18 rule checks](resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md)` as the first row directly under `## Resolved`.

Do not commit.
  </action>
  <verify>
    <automated>uv run lint-imports | grep -F 'pipeline_rules imports only models and reports (L18) KEPT' && uv run lint-imports | grep '^Contracts:' && uv run python -c 'import sys, tomllib; cs = tomllib.load(open(sys.argv[1], "rb"))["tool"]["importlinter"]["contracts"]; by = {c["name"]: c for c in cs}; new = by["pipeline_rules imports only models and reports (L18)"]; bad = set(new["forbidden_modules"]); need = {"code_factory." + m for m in "pipeline task_store lifecycle tick stages operations cli clients process render health".split()}; assert new["type"] == "forbidden" and new["source_modules"] == ["code_factory.pipeline_rules"] and need.issubset(bad) and bad.isdisjoint({"code_factory.models", "code_factory.reports", "code_factory.status"}); assert all("code_factory.pipeline_rules" in by[n]["source_modules"] for n in ("pure core and store make no subprocess or network calls (ARCH-02)", "core modules import neither clients nor process (ARCH-03, P2-D17)")); print("contract ok", len(cs))' pyproject.toml && grep -cx '    "code_factory.pipeline_rules",' pyproject.toml && test -f docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md && test ! -e docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md && grep '^Status:' docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md && grep '^Resolved in:' docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md && grep 'pipeline-module-mixes-loading-and-rules' docs/tech_debt/INDEX.md && grep -A1 '^## Resolved' docs/tech_debt/INDEX.md | tail -1 && grep -c 'pipeline_rules' docs/architecture/overview.md; grep -c 'load and validate the stage pipeline' docs/architecture/overview.md</automated>
  </verify>
  <done>
Expected output, in order:
- AC-7: `pipeline_rules imports only models and reports (L18) KEPT`, then `Contracts: 15 kept, 0 broken.`
- `contract ok 15`.
- `2` (pipeline_rules is in exactly the two purity source lists).
- AC-10: `Status: resolved`, then the `Resolved in: T-0029 commit "refactor(pipeline): move the L18 rule checks into pipeline_rules"` line.
- AC-11: exactly one INDEX line, and it contains `resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md`. The line printed after `## Resolved` is that same row.
- AC-12: a number of at least 1 (expected 2).
- The old bullet phrase count is `0`, so the `pipeline` bullet is narrowed to loading.

Baselines at 8011a7d:
- `Contracts: 14 kept, 0 broken.`
- The tomllib check raises KeyError.
- The indented pipeline_rules count is 0.
- The debt file is still in active/, and the INDEX row points at active/.
- The overview counts are 0 and 1.

Nothing is committed.
  </done>
</task>

<task type="auto">
  <name>Task 3: Gate and the single commit</name>
  <files>src/code_factory/pipeline_rules.py, src/code_factory/pipeline.py, tests/test_architecture.py, tests/test_pipeline.py, pyproject.toml, docs/architecture/overview.md, docs/tech_debt/INDEX.md, docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md, docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md</files>
  <read_first>
    - CLAUDE.md sections "How to verify (the gate)", "Finishing work properly" and "Capturing ideas and debt"
    - .code-factory/T-0029/plan.md Step 7, "Rollback" and "Risks"
  </read_first>
  <action>
No new edits. This task gates and commits the work of Tasks 1-2 as ONE commit (approved plan Step 7; CLAUDE.md "one concern per commit", with the debt resolution in the same commit as the fix).

(a) Run `make verify; echo "exit=$?"`. The last line must be `exit=0`, with a pytest summary that shows `passed` and no `failed` (AC-13).
- `make verify` covers ruff lint, the format check, mypy strict, import-linter, the fake-done marker scan and pytest.
- If it is red, fix only inside the 9 paths of this plan and within the spec non-goals (no logic, message or order changes), then re-run.
- Known flake: `tests/test_process.py::test_kill_group_stops_the_child_and_its_forked_helper` can fail with `ProcessLookupError` on `/proc/<pid>/stat`. This is a race already filed as debt (severity nice) at docs/tech_debt/active/2026-11-12-kill-group-test-races-on-proc-read.md. The planner's baseline run at 8011a7d hit it once (2437 passed, 1 failed), and the test then passed 5 of 5 in isolation.
  - If that test is the ONLY failure, re-run `make verify`, at most 2 more times, and record each flaky run in the SUMMARY.
  - Do not fix tests/test_process.py in this commit. It is outside the spec and would break the one-concern commit.
  - If it still fails after 2 re-runs, or if any other test fails, stop and surface it to the human.
  - The same rule applies when the pre-commit hook's make verify hits this flake: re-run the same commit command, within the same bound.

(b) Re-run the Task 1 and Task 2 automated commands once from the repo root (AC-1..AC-12 plus both verbatim diffs). Put the outputs and the make verify result line in the SUMMARY.

(c) Stage explicit paths only: `git add src/code_factory/pipeline_rules.py src/code_factory/pipeline.py tests/test_architecture.py tests/test_pipeline.py pyproject.toml docs/architecture/overview.md docs/tech_debt/INDEX.md docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md`. The `git mv` in Task 2 already staged the active/ deletion.
- Never use `git add -A` or `git add .`. The untracked `.code-factory/T-0029/` and `.planning/` files are not part of this refactor commit; prior quick tasks committed planning docs separately as `docs(quick-...)`.
- Then run the staged-set check: `diff <(git diff --cached --no-renames --name-only | LC_ALL=C sort) <(printf '%s\n' docs/architecture/overview.md docs/tech_debt/INDEX.md docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md pyproject.toml src/code_factory/pipeline.py src/code_factory/pipeline_rules.py tests/test_architecture.py tests/test_pipeline.py | LC_ALL=C sort) && echo staged-set-ok`. It must print `staged-set-ok`.

(d) Commit once with three -m paragraphs: subject, body, trailer.
- Subject, exactly: `refactor(pipeline): move the L18 rule checks into pipeline_rules`.
- Body, in normal prose (Conventional Commits, not caveman), covering:
  - why: pipeline.py mixed loading with the pure rule checks, which change for different reasons;
  - what moved: the rule functions, their constants and PipelineProblem, verbatim, into pipeline_rules, which imports only models and reports;
  - pipeline.py re-exports check_pipeline, PipelineProblem and BRIEF, so importers are unchanged;
  - one test monkeypatch now targets pipeline_rules.PR_BODY_TEMPLATE;
  - a forbidden import-linter contract and an AST allowlist test keep the module pure, and it joins the two core-purity contracts;
  - the debt item is resolved.
- The last paragraph is exactly `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never use --no-verify or --amend. The pre-commit hook re-runs ruff format and make verify. If the hook fails, nothing was committed: fix the problem, re-stage the same paths, re-run the staged-set check, and run the same commit command again.
- Do not push.

(e) Rollback path, recorded in the SUMMARY: `git revert <sha>` restores the single pipeline.py module. No task state, git behavior or data format changes, so there is nothing to migrate. No log line is added because no runtime decision branch changes; this is a structure-only move inside L18.

(f) In the SUMMARY, state whether any idea or debt item was filed (expected: none; the only debt touched is the item resolved here, at docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md).
  </action>
  <verify>
    <automated>git log -1 --format=%s && git log -1 --format='%(trailers:key=Co-Authored-By)' && diff <(git diff-tree --no-commit-id --no-renames --name-only -r HEAD | LC_ALL=C sort) <(printf '%s\n' docs/architecture/overview.md docs/tech_debt/INDEX.md docs/tech_debt/active/2026-11-09-pipeline-module-mixes-loading-and-rules.md docs/tech_debt/resolved/2026-11-09-pipeline-module-mixes-loading-and-rules.md pyproject.toml src/code_factory/pipeline.py src/code_factory/pipeline_rules.py tests/test_architecture.py tests/test_pipeline.py | LC_ALL=C sort) && echo commit-set-ok && LEFT=$(git status --porcelain -- src tests pyproject.toml docs) && test -z "$LEFT" && echo clean-tree-ok</automated>
  </verify>
  <done>
- `make verify; echo "exit=$?"` ended with `exit=0`, and its pytest summary has `passed` and no `failed` (AC-13). The result line is in the SUMMARY.
- `staged-set-ok` was printed before the commit.
- The post-commit verify prints:
  - `refactor(pipeline): move the L18 rule checks into pipeline_rules`
  - `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  - `commit-set-ok` (the commit holds exactly the 9 paths)
  - `clean-tree-ok` (nothing left uncommitted under src, tests, pyproject.toml or docs; git's exit status is captured first, so a failed `git status` cannot read as clean)
- Exactly one new commit sits on the branch for this change.

Baseline at 8011a7d (planner run): ruff reported all checks passed and the format check was clean (410 files); mypy reported no issues in 120 source files; lint-imports reported `Contracts: 14 kept, 0 broken.`; pytest gave 2437 passed and 1 failed. The single failure was the known kill_group flake described in action (a), and that test passed 5 of 5 on re-runs. The other checks in this task only exist after the commit.
  </done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| operator pipeline (factory.yaml / pinned copy) -> check_pipeline | Operator-written stage pipelines are validated by the moved rules. The boundary is unchanged, but a rule altered during the move would weaken it. |
| core purity layering (L18, ARCH-02, ARCH-03) | pipeline_rules must stay a pure module with no I/O, process, client or app-layer imports. |
| working tree -> git history | One commit must carry exactly this change, and nothing from the runner's `.code-factory/` or from `.planning/`. |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261113-ehn-01 | Tampering | rule functions moved into src/code_factory/pipeline_rules.py | medium | mitigate | Byte-for-byte extraction from 8011a7d; both verbatim diffs must be empty (Task 1 verify); 99 unchanged tests in tests/test_pipeline.py; check_pipeline(default_pipeline()) == []. |
| T-261113-ehn-02 | Tampering | imports of src/code_factory/pipeline_rules.py (layering erosion) | low | mitigate | A forbidden import-linter contract, the AST allowlist test test_pipeline_rules_imports_only_allowlisted_modules, and membership in the ARCH-02 (no subprocess or network) and ARCH-03/P2-D17 (no clients or process) contracts. make verify runs all of them. |
| T-261113-ehn-03 | Repudiation | debt record docs/tech_debt/ | low | mitigate | The debt item moves to resolved/ in the same commit, with a Resolved in line naming the commit; AC-10 and AC-11 gates. |
| T-261113-ehn-04 | Tampering | commit contents | low | mitigate | Explicit-path staging, the staged-set diff, and the post-commit commit-set diff exclude `.code-factory/` and `.planning/`; no --no-verify, so the pre-commit make verify always runs. |
| T-261113-ehn-SC | Tampering | npm/pip/cargo installs | low | accept | No dependency is added or installed. The pyproject.toml change is import-linter configuration only. |
</threat_model>

<verification>
Run from the repo root after Task 2 and again in Task 3 before committing:
- Spec AC-1..AC-12, using the exact commands in .code-factory/T-0029/spec.md and repeated in the Task 1 and Task 2 `<automated>` blocks.
- Rules verbatim diff: `diff <(git show 8011a7d:src/code_factory/pipeline.py | sed -n '33,53p;116,372p') <(sed -n '/^BRIEF = /,$p' src/code_factory/pipeline_rules.py)` must produce no output.
- Loader verbatim diff: `diff <(git show 8011a7d:src/code_factory/pipeline.py | sed -n '30,32p;52,115p;375,447p') <(sed -n '/^DEFAULT_PIPELINE_FILE = /,$p' src/code_factory/pipeline.py)` must produce no output.
- AC-13: `make verify; echo "exit=$?"` ends with `exit=0`.
- After the commit: the Task 3 automated command prints the subject, the Co-Authored-By trailer, `commit-set-ok` and `clean-tree-ok`.
</verification>

<success_criteria>
- src/code_factory/pipeline_rules.py exists and holds PipelineProblem, the 6 constants and the 20 rule functions. They are byte-identical to 8011a7d, and the only code_factory imports are models and reports.
- src/code_factory/pipeline.py holds only loading. Its loader text is byte-identical to 8011a7d, and it re-exports check_pipeline, PipelineProblem and BRIEF. No other importer is edited.
- tests/test_pipeline.py differs from 8011a7d by one line (the monkeypatch target) and reports 99 passed. tests/test_architecture.py has the new allowlist test, and it passes.
- lint-imports reports `Contracts: 15 kept, 0 broken.` with the new contract KEPT.
- The debt item is resolved and moved, its INDEX row points at resolved/, and overview.md lists pipeline_rules.
- `make verify` exits 0, and exactly one commit `refactor(pipeline): move the L18 rule checks into pipeline_rules` contains exactly the 9 paths and ends with the Co-Authored-By line.
</success_criteria>

<output>
Create `.planning/quick/261113-ehn-t-0029-move-l18-rule-checks-into-pipelin/261113-ehn-SUMMARY.md` when done. Include:
- the red-run output from Task 1 (c);
- the AC-7 baseline from Task 2;
- the AC-1..AC-13 results and the make verify result line;
- the commit sha;
- the rollback path (`git revert <sha>`);
- whether any idea or debt item was filed.
</output>