# T-0030 spec: discuss and plan prompts name one worktree-relative file path

## Goal
`src/code_factory/prompts/discuss.md` and `src/code_factory/prompts/plan.md` currently say
"in the task directory". Agents take that to mean the task store dir, and
`code-factory report` rejects it (`checked_source` in `operations.py`: "is outside the
task worktree"). Replace that phrase with one explicit path, relative to the task
worktree, built from the existing `$task` placeholder:

- discuss.md step 2: write the spec to `.code-factory/$task/spec.md` (relative to the
  task worktree root) and set `spec_file` to that path.
- plan.md step 2: write the plan to `.code-factory/$task/plan.md` (relative to the
  task worktree root) and set `plan_file` to that path.

`.code-factory/<task>/spec.md` and `plan.md` are already where most earlier tasks put
them (`.code-factory/T-0006` ... `T-0013`), so this writes the existing convention down.
Rendering already fills `$task` (`render_stage_message`), so there are no code changes
outside the prompts and tests.

Tests in `tests/test_render.py`: render the shipped discuss and plan prompts from
`default_pipeline()` with task `T-0001` and assert the message contains
`.code-factory/T-0001/spec.md` (discuss) or `.code-factory/T-0001/plan.md` (plan), and
does not contain `task directory`.

Debt bookkeeping in the same commit: the item
`docs/tech_debt/active/2026-11-13-spec-and-plan-file-location-unstated.md` exists on
`origin/main` (not yet on this branch; bring main in first if it is missing). Flip
`Status: resolved`, add the fix sha, `git mv` it to `docs/tech_debt/resolved/`, and move
its INDEX row.

## Non-goals
- No change to `checked_source` or other report path validation.
- No change to other prompts (implement, review, ...) or to where report JSON files go.
- No moving or cleanup of existing spec/plan files of earlier tasks.
- No new template placeholder; reuse `$task`.

## Acceptance checks
1. `grep -c 'task directory' src/code_factory/prompts/discuss.md src/code_factory/prompts/plan.md` -> expected: both lines end in `:0`.
2. `grep -c '\.code-factory/\$task/spec\.md' src/code_factory/prompts/discuss.md` -> expected: a number of 1 or more.
3. `grep -c '\.code-factory/\$task/plan\.md' src/code_factory/prompts/plan.md` -> expected: a number of 1 or more.
4. `uv run python -c "from code_factory.pipeline import default_pipeline; from code_factory.render import PromptInputs, produces_schema_text, render_stage_message; p=default_pipeline(); s={x.name:x for x in p.stages}; d=s['discuss']; m=render_stage_message(d, p.prompts['discuss'], PromptInputs('T-0042', {n:'<'+n+'>' for n in d.consumes}, '', produces_schema_text(d))); print('.code-factory/T-0042/spec.md' in m)"` -> expected: prints `True`.
5. `uv run python -c "from code_factory.pipeline import default_pipeline; from code_factory.render import PromptInputs, produces_schema_text, render_stage_message; p=default_pipeline(); s={x.name:x for x in p.stages}; d=s['plan']; m=render_stage_message(d, p.prompts['plan'], PromptInputs('T-0042', {n:'<'+n+'>' for n in d.consumes}, '', produces_schema_text(d))); print('.code-factory/T-0042/plan.md' in m)"` -> expected: prints `True`.
6. `grep -n 'code-factory/T-0001/spec.md\|code-factory/T-0001/plan.md' tests/test_render.py` -> expected: at least one matching line for each of the two paths.
7. `make verify` -> expected: exits 0; pytest summary line shows `passed` and no `failed`.
8. `ls docs/tech_debt/resolved/ | grep -c spec-and-plan-file-location-unstated; ls docs/tech_debt/active/ | grep -c spec-and-plan-file-location-unstated` -> expected: prints `1` then `0`.

## Open questions
None.
