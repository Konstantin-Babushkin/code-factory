# T-0032 plan — ProcessStartError names a missing working directory

One commit: `fix(process): name a missing working directory in ProcessStartError`.

## Step 1 — failing tests (tests/test_process.py)
Add next to `test_run_missing_binary_raises_start_error`:

- `test_run_missing_cwd_names_the_directory(tmp_path)`:
  `missing = tmp_path / "gone"`; `run([str(make_stub(tmp_path / "bin", "tool").script)], cwd=missing, env=stub_env(), timeout=5)`
  raises `ProcessStartError`; assert `raised.value.reason == f"working directory not found: {missing}"`
  and `str(raised.value) == f"cannot start tool: working directory not found: {missing}"`.
- `test_run_cwd_that_is_a_file_names_the_directory(tmp_path)`: `cwd = tmp_path / "file"`, `cwd.write_text("x")`;
  same assertions.
- `test_run_missing_cwd_logs_start_failure(tmp_path, caplog)`: under
  `caplog.at_level(logging.INFO, logger=LOGGER_NAME)`, one record from `LOGGER_NAME`
  with message `"process failed to start"`, level WARNING, `record.command == "tool"`.

Check: `uv run pytest tests/test_process.py -k cwd` -> the 3 new tests fail (today the reason is `No such file or directory` / `Not a directory`).

## Step 2 — the fix (src/code_factory/process.py)
In `run`, right after `program = Path(argv[0]).name` and before `started`/`Popen`:

```python
if cwd is not None and not cwd.is_dir():
    logger.warning("process failed to start", extra={"command": program, "cwd": str(cwd)})
    raise ProcessStartError(program, f"working directory not found: {cwd}")
```

Keep it inline (3 lines; no helper). Do not touch `run_attached`, `spawn_detached`,
the `except OSError` branch, or any caller.

Check: `uv run pytest tests/test_process.py` -> all pass, including the existing
`test_run_missing_binary_raises_start_error`.

## Step 3 — caller-level test (tests/test_github_client.py)
After `test_pr_state_reports_a_missing_gh_program` add
`test_pr_state_names_a_missing_checkout(tmp_path)`: build `GitHubClient` with a real
gh stub (`make_stub(tmp_path / "bin", "gh")`, as the neighbouring tests do via
`client_with`) and `checkout=tmp_path / "removed"`; `pr_state(CLI_PR_URL)` raises
`CodeHostError` matching `working directory not found`.

Check: `uv run pytest tests/test_github_client.py -k checkout` -> passes.

## Step 4 — debt bookkeeping (same commit)
- `git mv docs/tech_debt/active/2026-11-09-process-start-error-blames-program.md docs/tech_debt/resolved/`
- In the file: `Status: active` -> `Status: resolved`; add below it
  `Resolved in: commit "fix(process): name a missing working directory in ProcessStartError" (T-0032)`
  (repo convention: commit subject, since a commit cannot hold its own sha).
- `docs/tech_debt/INDEX.md`: remove the `[nice] [ProcessStartError blames the program when cwd is missing](active/...)`
  row from `## Active`, add it under `## Resolved` with link `resolved/2026-11-09-process-start-error-blames-program.md`.

Check: spec acceptance check 4 prints `1`; `grep -c process-start-error docs/tech_debt/INDEX.md` -> `1` and the row links `resolved/`.

## Step 5 — gate
Run the spec acceptance checks 1–3 as written, then `make verify` -> exit 0, no `failed`.
Commit (Conventional Commits, Co-Authored-By trailer).

## Coverage
| Spec check | Step |
|---|---|
| 1 missing cwd message | 2 (tests 1, 3) |
| 2 existing cwd runs | 2 (existing tests) |
| 3 missing binary unchanged | 2 (existing test) |
| 4 debt moved | 4 |
| 5 make verify | 5 |
