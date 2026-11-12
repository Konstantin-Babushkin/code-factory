# T-0014 spec: one shared, durable atomic-write helper

## Goal
`stages/command.py` has its own `write_file_atomic` (fixed temp name `.<name>.tmp`, no fsync).
It writes `command.started` and `pid`, crash-recovery state. Move the durable helper that
`task_store.py` already has into a new leaf module `src/code_factory/fsutil.py` and make both
`task_store.py` and `stages/command.py` use it.

## Changes
1. New `src/code_factory/fsutil.py` holding, moved verbatim from `task_store.py`:
   `fsync_directory`, `write_bytes_atomic`, `write_text_atomic` (mkstemp unique temp name in the
   target dir, `os.fsync` on the file, `replace`, fsync of the parent dir, temp removed on error).
   Call fsync as `os.fsync(...)` (module-qualified, as today). Imports only stdlib; no
   `code_factory` import.
2. `task_store.py`: delete the three definitions, `from code_factory.fsutil import fsync_directory,
   write_bytes_atomic, write_text_atomic`. Existing `from code_factory.task_store import
   write_text_atomic` in tests keeps working (name stays importable); do not edit those tests.
3. `stages/command.py`: delete `write_file_atomic`, import `write_text_atomic` from
   `code_factory.fsutil`, use it for `STARTED_FILE` and `PID_FILE`. The shell wrapper's
   `exit_code` write is out of scope (shell `mv`).
4. `pyproject.toml` import-linter: add a forbidden contract with
   `source_modules = ["code_factory.fsutil"]` and `forbidden_modules` = every other top-level
   `code_factory` module/package (name must mention fsutil, e.g. "fsutil is a leaf: imports no
   code_factory module"); add `code_factory.fsutil` to the ARCH-02 "no subprocess or network" source list.
5. Test: `tests/test_fsutil.py` covering fsync called, unique temp name (pre-existing
   `.<name>.tmp` does not break the write), temp removed on failure.
6. Tech debt: flip the item to `Status: resolved` + commit sha, `git mv` to
   `docs/tech_debt/resolved/`, move the INDEX row, same commit.

## Non-goals
- Making the wrapper's `exit_code` write fsync'd.
- Changing `append_block`, journal writes or any other task_store behavior.
- Renaming callers of `write_text_atomic` elsewhere.

## Acceptance checks
1. `grep -rlE "def (write_file_atomic|write_text_atomic|write_bytes_atomic|fsync_directory)\b" src/` -> expected: exactly one line, `src/code_factory/fsutil.py`.
2. `grep -c "code_factory" src/code_factory/fsutil.py` -> expected: `0`.
3. `grep -l "from code_factory.fsutil import" src/code_factory/stages/command.py src/code_factory/task_store.py` -> expected: both paths printed.
4. `grep -c 'source_modules = \["code_factory.fsutil"\]' pyproject.toml` -> expected: `1`.
5. `uv run lint-imports 2>&1 | tail -1` -> expected: `Contracts: 15 kept, 0 broken.`
6. `uv run python -c "import os,tempfile,pathlib; from code_factory import fsutil; calls=[]; real=os.fsync; os.fsync=lambda fd:(calls.append(fd),real(fd))[1]; d=pathlib.Path(tempfile.mkdtemp()); (d/'.pid.tmp').mkdir(); fsutil.write_text_atomic(d/'pid','42\n'); print((d/'pid').read_text().strip(), len(calls)>=2, sorted(p.name for p in d.iterdir()))"` -> expected: `42 True ['.pid.tmp', 'pid']` (fsync on file + dir; the old fixed-name helper raised IsADirectoryError here).
7. `uv run pytest tests/test_fsutil.py tests/test_stage_command.py tests/test_task_store.py -q 2>&1 | tail -1` -> expected: a line with `passed` and no `failed` or `error`.
8. `ls docs/tech_debt/resolved/2026-11-10-command-atomic-write-duplicates-store-helper.md && grep -c "Status: resolved" docs/tech_debt/resolved/2026-11-10-command-atomic-write-duplicates-store-helper.md` -> expected: the path, then `1`; and `ls docs/tech_debt/active/2026-11-10-command-atomic-write-duplicates-store-helper.md` fails.
9. `make verify 2>&1 | tail -3` -> expected: pytest summary line with `passed`, no `failed`, exit code 0.

## Open questions
None.
