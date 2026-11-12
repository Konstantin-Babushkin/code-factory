# T-0014 plan: shared durable atomic write in `code_factory/fsutil.py`

Spec: `.code-factory/T-0014/spec.md`. One commit at the end:
`refactor(fsutil): share the durable atomic write between store and command stage`.

## Step 1 — create the leaf module
File: `src/code_factory/fsutil.py` (new).
Move verbatim from `src/code_factory/task_store.py:121-146`: `fsync_directory`,
`write_bytes_atomic`, `write_text_atomic`. Imports: `os`, `tempfile`, `from pathlib import Path`
only. Keep `os.fsync(...)` module-qualified (acceptance check 6 patches `os.fsync`).
Check: `grep -c "code_factory" src/code_factory/fsutil.py` -> `0`.

## Step 2 — store uses it
File: `src/code_factory/task_store.py`.
Delete the three definitions; add
`from code_factory.fsutil import fsync_directory, write_bytes_atomic, write_text_atomic`.
Keep `import os` (still used by `append_block` / journal fsync, lines ~154, ~169). Drop
`import tempfile` if ruff reports it unused. Tests importing `write_text_atomic` from
`task_store` are untouched and keep working via the re-import (ruff: the names are used in the
module, so no F401; if mypy strict reports an implicit re-export, import that one name as
`write_text_atomic as write_text_atomic`).
Check: `uv run pytest tests/test_task_store.py -q` passes.

## Step 3 — command stage uses it
File: `src/code_factory/stages/command.py`.
Delete `write_file_atomic` (lines 64-67); add `from code_factory.fsutil import write_text_atomic`;
replace both calls (`STARTED_FILE`, `PID_FILE`) with `write_text_atomic`. Wrapper script unchanged.
Check: `uv run pytest tests/test_stage_command.py -q` passes;
`grep -rlE "def (write_file_atomic|write_text_atomic|write_bytes_atomic|fsync_directory)\b" src/`
-> only `src/code_factory/fsutil.py`.

## Step 4 — import-linter contract
File: `pyproject.toml`.
- Append to the ARCH-02 contract `source_modules`: `"code_factory.fsutil"`.
- New contract:
  ```toml
  [[tool.importlinter.contracts]]
  name = "fsutil is a leaf: imports no code_factory module (T-0014)"
  type = "forbidden"
  source_modules = ["code_factory.fsutil"]
  forbidden_modules = [
      "code_factory.alerts", "code_factory.build_info", "code_factory.cli",
      "code_factory.clients", "code_factory.daemon", "code_factory.debt_feeder",
      "code_factory.health", "code_factory.lifecycle", "code_factory.models",
      "code_factory.operations", "code_factory.pipeline", "code_factory.ports",
      "code_factory.process", "code_factory.render", "code_factory.reports",
      "code_factory.scoring", "code_factory.stages", "code_factory.stats",
      "code_factory.status", "code_factory.task_store", "code_factory.tick",
      "code_factory.usage", "code_factory.watchdog", "code_factory.watchdog_checks",
  ]
  ```
  (one module per line, matching file style).
Check: `uv run lint-imports 2>&1 | tail -1` -> `Contracts: 15 kept, 0 broken.`;
`grep -c 'source_modules = \["code_factory.fsutil"\]' pyproject.toml` -> `1`.

## Step 5 — tests
File: `tests/test_fsutil.py` (new). Three tests, `tmp_path`, `monkeypatch`:
1. `test_write_text_atomic_fsyncs_file_and_directory`: wrap `os.fsync` counting calls; write;
   content equals input, count >= 2.
2. `test_write_text_atomic_ignores_existing_fixed_temp_name`: `mkdir tmp_path/".pid.tmp"`;
   write `pid`; content correct; dir listing == `[".pid.tmp", "pid"]`.
3. `test_write_bytes_atomic_removes_temp_on_failure`: monkeypatch `os.replace`-path —
   patch `pathlib.Path.replace` to raise `OSError`; `pytest.raises(OSError)`; target absent,
   listing empty.
Check: `uv run pytest tests/test_fsutil.py -q` -> 3 passed; acceptance check 6 one-liner prints
`42 True ['.pid.tmp', 'pid']`.

## Step 6 — resolve the debt item
- `git mv docs/tech_debt/active/2026-11-10-command-atomic-write-duplicates-store-helper.md docs/tech_debt/resolved/`
- In the file: `Status: resolved`; add line after it:
  `Resolved in: T-0014 commit "refactor(fsutil): share the durable atomic write between store and command stage"`
  (repo convention — a commit cannot hold its own sha).
- `docs/tech_debt/INDEX.md`: remove the line under `## Active` (line 59), add at top of
  `## Resolved`:
  `- [must] [Command executor's atomic write duplicates the store helper without fsync](resolved/2026-11-10-command-atomic-write-duplicates-store-helper.md)`
Check: acceptance check 8.

## Step 7 — gate and commit
`make verify` -> exit 0, pytest line `passed`, no `failed`. Then one commit with all of the above.
Rollback: `git revert <sha>` restores both helpers; no task-state format changes.
