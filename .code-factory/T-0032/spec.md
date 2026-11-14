# T-0032 spec — ProcessStartError names the missing working directory

## Goal
`code_factory.process.run` checks `cwd` before starting the child. When `cwd` is
not `None` and `cwd.is_dir()` is false, it raises
`ProcessStartError(program, f"working directory not found: {cwd}")` without
calling `subprocess.Popen`, and logs a warning `"process failed to start"` with
the same `extra={"command": program, ...}` shape as the existing start-failure
branch. The message becomes:

    cannot start gh: working directory not found: /path/to/checkout

Callers (`clients/github.py`, `clients/git.py`, ...) need no change: they already
wrap `ProcessError` into their own errors via `str(error)`.

Decide/act split: the check is a small branch at the top of `run` (or a private
helper `_require_directory(program, cwd)`); keep it surgical.

## Non-goals
- No change to `run_attached` / `spawn_detached` (they take no `cwd`).
- No change to the missing-binary message (`cannot start <prog>: No such file or directory`).
- No new exception type; the race where `cwd` disappears between the check and
  `Popen` keeps the old message (acceptable).
- No change to callers or to how `CodeHostError` formats.

## Tests (tests/test_process.py)
- `run([...], cwd=tmp_path / "gone", ...)` raises `ProcessStartError`; `str()` contains
  `working directory not found` and the path; `.reason` starts with `working directory not found`.
- `cwd` pointing at a regular file raises the same error.
- Existing missing-binary test still passes unchanged.
- Optionally in tests/test_github_client.py: a client whose checkout is missing
  raises `CodeHostError` whose message contains `working directory not found`.

## Debt bookkeeping (same commit as the fix)
`git mv docs/tech_debt/active/2026-11-09-process-start-error-blames-program.md docs/tech_debt/resolved/`,
set `Status: resolved`, add `Resolved in: <sha>`, move the INDEX row to Resolved.

## Acceptance checks

1. ```
uv run python -c "from pathlib import Path; from code_factory.process import run, ProcessStartError
try: run(['git', '--version'], cwd=Path('/nonexistent-cf-checkout'), env={'PATH': '/usr/bin:/bin'}, timeout=5)
except ProcessStartError as e: print(e)" 2>/dev/null | grep -Fx 'cannot start git: working directory not found: /nonexistent-cf-checkout' -> expected: prints exactly `cannot start git: working directory not found: /nonexistent-cf-checkout`, exit 0
```

2. ```
uv run python -c "from pathlib import Path; from code_factory.process import run, ProcessStartError
print(run(['git', '--version'], cwd=Path('/tmp'), env={'PATH': '/usr/bin:/bin'}, timeout=5).returncode)" 2>/dev/null -> expected: prints `0` (an existing cwd still runs normally)
```

3. ```
uv run python -c "from pathlib import Path; from code_factory.process import run, ProcessStartError
try: run(['/nonexistent-cf-binary'], cwd=None, env={'PATH': '/usr/bin:/bin'}, timeout=5)
except ProcessStartError as e: print(e)" 2>/dev/null -> expected: prints `cannot start nonexistent-cf-binary: No such file or directory` (missing-binary message unchanged)
```

4. ```
test -f docs/tech_debt/resolved/2026-11-09-process-start-error-blames-program.md && ! test -e docs/tech_debt/active/2026-11-09-process-start-error-blames-program.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-process-start-error-blames-program.md -> expected: prints `1`, exit 0 (debt item moved to resolved with Status: resolved)
```

5. ```
make verify -> expected: exit 0; pytest summary line contains `passed` and no `failed`
```
