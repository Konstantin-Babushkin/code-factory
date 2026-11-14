# T-0030 plan

Spec: `.code-factory/T-0030/spec.md`. Prompts-only fix plus render tests and the debt
item. No production Python changes.

## Step 1: bring origin/main into the branch
- Action: `git fetch origin && git merge --no-edit origin/main`. If there are conflicts,
  resolve them; this branch only adds `.code-factory/T-0030/`, so none are expected.
- Why: the debt item `docs/tech_debt/active/2026-11-13-spec-and-plan-file-location-unstated.md`
  exists only on main. Main also dropped `docs/tech_debt/INDEX.md` (L34/L35: the
  directories are the index), so after the merge there is **no INDEX row to move**. Do
  not re-create INDEX.md.
- Check: `ls docs/tech_debt/active/2026-11-13-spec-and-plan-file-location-unstated.md`
  exists, and `test ! -e docs/tech_debt/INDEX.md`.

## Step 2: discuss prompt names the spec path
- File: `src/code_factory/prompts/discuss.md`, "What to do" step 2.
- Replace
  `2. Write the spec file (goal, non-goals, acceptance checks, open questions) in the task\n   directory and set \`spec_file\` to its path.`
  with
  `2. Write the spec file (goal, non-goals, acceptance checks, open questions) to\n   \`.code-factory/$task/spec.md\`, relative to the root of the task worktree, and set\n   \`spec_file\` to that path.`
  Keep the rest of step 2 (the `<steps> -> expected:` sentences) as it is. Keep lines at
  or under the file's current width (about 90 chars).
- Check: `grep -c 'task directory' src/code_factory/prompts/discuss.md` -> `0`;
  `grep -c '\.code-factory/\$task/spec\.md' src/code_factory/prompts/discuss.md` -> `1`.

## Step 3: plan prompt names the plan path
- File: `src/code_factory/prompts/plan.md`, "What to do" step 2.
- Replace
  `2. Write the plan file (small steps, each with the files it changes and the check that\n   proves it) in the task directory and set \`plan_file\` to its path.`
  with
  `2. Write the plan file (small steps, each with the files it changes and the check that\n   proves it) to \`.code-factory/$task/plan.md\`, relative to the root of the task\n   worktree, and set \`plan_file\` to that path.`
- Check: `grep -c 'task directory' src/code_factory/prompts/plan.md` -> `0`;
  `grep -c '\.code-factory/\$task/plan\.md' src/code_factory/prompts/plan.md` -> `1`.

## Step 4: render tests
- File: `tests/test_render.py`. Add next to
  `test_implement_prompt_runs_gsd_quick_validate`, reusing the existing imports
  (`default_pipeline`, `PromptInputs`, `produces_schema_text`, `render_stage_message`,
  `pytest`):

  ```python
  @pytest.mark.parametrize(
      ("stage_name", "path"),
      [
          ("discuss", ".code-factory/T-0001/spec.md"),
          ("plan", ".code-factory/T-0001/plan.md"),
      ],
  )
  def test_spec_and_plan_prompts_name_a_worktree_relative_file(stage_name: str, path: str) -> None:
      pipeline = default_pipeline()
      stage = next(stage for stage in pipeline.stages if stage.name == stage_name)
      artifacts = {name: f"<{name}>" for name in stage.consumes}
      prompt_inputs = PromptInputs("T-0001", artifacts, "", produces_schema_text(stage))

      message = render_stage_message(stage, pipeline.prompts[stage_name], prompt_inputs)

      assert path in message
      assert "task directory" not in message
  ```
  The two literal paths make spec check 6 (`grep` for `code-factory/T-0001/spec.md` and
  `.../plan.md` in tests/test_render.py) match.
- Check: `uv run pytest tests/test_render.py -q -k worktree_relative` -> `2 passed`.
  Before steps 2-3 the same test fails (confirms it tests the change).

## Step 5: resolve the debt item
- `git mv docs/tech_debt/active/2026-11-13-spec-and-plan-file-location-unstated.md docs/tech_debt/resolved/`
- In the moved file: `Status: active` -> `Status: resolved`, and add the line
  `Resolved in: T-0030 commit "fix(prompts): name the worktree path for spec and plan files"`
  right after `Status:` (same form as other resolved items). Leave the other fields.
- Check: `ls docs/tech_debt/resolved/ | grep -c spec-and-plan-file-location-unstated` -> `1`;
  `ls docs/tech_debt/active/ | grep -c spec-and-plan-file-location-unstated` -> `0`.

## Step 6: gate and commit
- Run `make verify` -> exits 0, pytest line shows `passed`, no `failed`.
- Run the spec's checks 4 and 5 (the `uv run python -c ...` renders for T-0042) -> both
  print `True`.
- One commit for steps 2-5: `fix(prompts): name the worktree path for spec and plan files`
  (Conventional Commits, with the attribution trailer). The merge from step 1 is its own
  merge commit.

## Rollback
Revert the fix commit: the prompts return to the old wording and the debt file goes back
to `active/`. No task state or git history rewrite is involved.

## Acceptance check coverage
1 -> steps 2, 3. 2 -> step 2. 3 -> step 3. 4, 5 -> steps 2, 3, run in step 6.
6 -> step 4. 7 -> step 6. 8 -> step 5 (needs step 1).
