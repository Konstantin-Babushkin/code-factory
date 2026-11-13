# T-0023 plan

One commit: `fix(render): cap PR body length per artifact block and overall`.
All logic is pure, in `src/code_factory/render.py`. `tick.py`, `stages/publish_pr.py` and the GitHub
client do not change. Run the targeted check after each step, `make verify` once at the end.

## Step 1: limits and the block clip (src/code_factory/render.py)
Next to `SUMMARY_LIMIT`/`NOTE_LIMIT`, add:

```python
ARTIFACT_LIMIT = 10000
BODY_LIMIT = 65000
CLIP_MARK = "… clipped; full text: `code-factory show {task}`"
```

Add the pure helpers below, after `_clip`:

```python
def _clip_block(text: str, limit: int, task_id: str, name: str) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = head.rfind("\n")
    kept = head[:cut] if cut > 0 else head
    return f"{kept}\n{CLIP_MARK.format(task=task_id)}, file artifacts/{name}.json"


def _clip_body(text: str, task_id: str) -> str:
    if len(text) <= BODY_LIMIT:
        return text
    tail = f"\n{CLIP_MARK.format(task=task_id)}\n"
    return text[: BODY_LIMIT - len(tail)] + tail
```

Use the `CLIP_MARK` string exactly as shown: U+2026, then ` clipped; full text: `, then the backticked
command. The acceptance checks match on it.

Check: `uv run ruff check src/code_factory/render.py && uv run mypy src/code_factory/render.py` gives no errors.

## Step 2: wire the clips into render_pr_body (src/code_factory/render.py)
- `_details_block(consumed, task_id: str)`: each section becomes
  `_clip_block(artifact_markdown(artifact), ARTIFACT_LIMIT, task_id, artifact.name)`.
- In `render_pr_body`, replace `**inputs.artifacts` with
  `**{name: _clip_block(text, ARTIFACT_LIMIT, inputs.task_id, name) for name, text in inputs.artifacts.items()}`.
  This covers old-style `$spec`/`$brief` placeholders.
- Pass `inputs.task_id` to `_details_block`.
- The final line becomes
  `return _clip_body(BLANK_RUNS.sub("\n\n", Template(template).substitute(values)).strip() + "\n", inputs.task_id)`.
  Split it over two lines (a local `text`) if ruff's 100-character limit needs it.
- Leave `artifact_markdown` unchanged. `tick.py` still builds unclipped `artifacts`, and `render_pr_body` clips them.

Check: spec acceptance checks 1–4 (the `uv run python - <<'EOF'` scripts) print `True True True True True`,
`False 3`, `True True` and `True True`.

## Step 3: tests (tests/test_render.py)
Import `ARTIFACT_LIMIT` and `BODY_LIMIT`. Use the existing `body()`/`artifact()` helpers and add:
1. `test_an_artifact_block_over_the_limit_is_clipped_at_a_line_with_a_pointer`: an artifact with a
   `cases` list of 500 lines of 100 chars. The body has exactly one
   `` clipped; full text: `code-factory show T-0001`, file artifacts/<name>.json `` line. The text before
   the pointer ends on a full line: the line before the pointer is a whole `  - zzz…` item. `</details>` is still last.
2. `test_an_artifact_block_at_the_limit_is_unchanged`: build a `PrArtifact` whose `artifact_markdown` has
   length exactly `ARTIFACT_LIMIT`. One `text` field is `"y" * (ARTIFACT_LIMIT - len("**a**\n- text: "))`;
   assert the length first. The body contains the block verbatim and has no `clipped`.
3. `test_an_old_style_placeholder_is_clipped_with_the_same_pointer`: `render_pr_body("$task\n\n$spec", ...)`
   with a 200 000-char multi-line spec. The pointer names `artifacts/spec.json`.
4. `test_many_large_artifacts_keep_the_body_under_the_body_limit`: 12 artifacts of 50 000 chars each.
   `len(text) <= BODY_LIMIT` and `text.rstrip().endswith("clipped; full text: `code-factory show T-0001`")`.
5. `test_a_block_with_no_newline_is_cut_at_the_limit`: one `text` field of `"q" * 30000` on a single line.
   The clipped block is the first `ARTIFACT_LIMIT` chars plus the pointer line.

Existing render tests stay green without edits.

Check: `uv run pytest tests/test_render.py -q` reports all passed.

## Step 4: resolve the debt item (docs/tech_debt)
- In `docs/tech_debt/active/2026-11-11-pr-body-has-no-length-cap.md`, set `Status: resolved` and add
  `Resolved in: <sha>` under it. In a single-commit flow, the sha is filled by amending once the commit
  exists (`git commit --amend --no-edit` after editing the line), as previous resolved items do.
  If amending is not allowed, write `Resolved in: this commit`.
- `git mv` the file to `docs/tech_debt/resolved/`.
- In `docs/tech_debt/INDEX.md`, delete the row
  `- [must] [PR body has no length cap](active/2026-11-11-pr-body-has-no-length-cap.md)` from `## Active`.
  Add `- [must] [PR body has no length cap](resolved/2026-11-11-pr-body-has-no-length-cap.md)` as the first
  row under `## Resolved`.

Check: spec acceptance check 6 prints `1` and `1` and exits 0.

## Step 5: gate
`make verify; echo EXIT=$?`. The last line is `EXIT=0`, and the pytest line shows no failed or error tests.
Then commit (Conventional Commit message from the top, with the Co-Authored-By trailer).

## Rollback
One commit touching only render.py, tests and docs. `git revert <sha>` restores the uncapped body.
Task state is not touched.
