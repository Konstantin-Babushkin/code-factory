# T-0017 plan — add dropped extras to LOG_FIELDS

Spec: .code-factory/T-0017/spec.md (approved). Option B: extend the allowlist; the
formatter body does not change.

## Step 1 — guard test first (red)
File: tests/test_architecture.py (already uses `ast` and `PACKAGE_DIR`).
Add `test_every_logged_extra_key_is_in_log_fields`:
- import `from code_factory import cli` (add `cli` to the existing import line).
- For each `PACKAGE_DIR.rglob("*.py")`, `ast.walk(ast.parse(...))` and collect the
  string-constant keys of `ast.Dict` nodes that are:
  (a) the value of an `ast.keyword` with `arg == "extra"`;
  (b) the value of an `ast.Assign` whose single target is `ast.Name(id="extra")`;
  (c) the value of an `ast.Return` inside an `ast.FunctionDef` whose name ends in
      `_log_extra`.
  `**splat` entries have `key is None`; skip them.
- `assert sorted(keys - set(cli.LOG_FIELDS)) == []`.
Check: `uv run pytest -q tests/test_architecture.py -k log_fields` fails listing
`['base_ref', 'base_sha', 'error', 'operation', 'worktree']`. If it lists anything else,
that key is also dropped today: add it in step 2 too and note it in the commit.

## Step 2 — extend LOG_FIELDS (green)
File: src/code_factory/cli.py, `LOG_FIELDS` tuple: append `"worktree"`, `"base_ref"`,
`"base_sha"`, `"operation"`, `"error"` after `"interval_seconds"`. Nothing else in
`JsonLogFormatter` changes.
Check: the step 1 test passes; spec acceptance checks 1 and 2 print the expected output.

## Step 3 — formatter test
File: tests/test_tick_tracer.py, next to
`test_log_formatter_keeps_every_key_the_phase_logs_and_drops_the_rest`.
Add `test_log_formatter_keeps_worktree_and_git_context_keys`: build a record with
`logging.makeLogRecord({"name": "code_factory.stages.worktree", "msg": "m",
"worktree": "/w", "base_ref": "origin/main", "base_sha": "abc",
"operation": "git fetch", "error": "boom", "prompt": "p"})`, format with
`cli.JsonLogFormatter()`, `json.loads`, assert those five key/value pairs are present
and `"prompt" not in payload`.
Check: `uv run pytest -q tests/test_tick_tracer.py -k log_formatter` -> all passed.

## Step 4 — decision log
File: docs/architecture/decision_log.md, OBS-02 bullet (around line 864-867). Replace
"Extras outside the allowlist are still dropped (debt
`2026-11-10-json-log-formatter-drops-extras`)." with: "Extras outside the allowlist are
still dropped. Amended 2026-11-13 (T-0017): `worktree`, `base_ref`, `base_sha`,
`operation` and `error` joined `LOG_FIELDS`; `tests/test_architecture.py` fails when a
literal `extra=` key is missing from it."
Check: `grep -n "T-0017" docs/architecture/decision_log.md` -> one line.

## Step 5 — resolve the debt item
- `git mv docs/tech_debt/active/2026-11-10-json-log-formatter-drops-extras.md
  docs/tech_debt/resolved/`.
- In the moved file: `Status: active` -> `Status: resolved`; add a line
  `Resolved in: T-0017 commit "fix(logs): emit worktree and git context keys in JSON logs"`
  right after Status (same shape as other resolved items; a sha cannot be known inside
  its own commit).
- docs/tech_debt/INDEX.md: delete the row at the `## Active` section (line 54) and add
  `- [must] [JSON log formatter drops extras outside LOG_FIELDS](resolved/2026-11-10-json-log-formatter-drops-extras.md)`
  at the end of the `## Resolved` list.
Check: spec acceptance checks 3 and 4.

## Step 6 — gate and commit
- `make verify` -> exits 0, pytest line "N passed".
- One commit with steps 1-5 (one concern):
  `fix(logs): emit worktree and git context keys in JSON logs`, body naming the five
  keys and the guard test, ending with the Co-Authored-By trailer.
- Do not commit `.code-factory/T-0017/` unless the runner expects it (it is untracked
  today; leave as is).
Check: spec acceptance checks 1-6 all as written.

## Rollback
Single commit; `git revert <sha>` restores the allowlist, tests, docs and the debt row.
No task state or git-client behavior changes.
