# T-0013 plan

One commit: `fix(process): kill the whole process group on timeout; type stale git locks`.
Run `make verify` once at the end; run the named targeted check after each step.

## Step 1 — `process.run` kills the process group (src/code_factory/process.py)
Replace the `subprocess.run(...)` call inside `run` (not `run_attached`) with:

```python
process = subprocess.Popen(
    list(argv),
    cwd=cwd,
    env=dict(env),
    stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    start_new_session=True,
)
try:
    stdout, stderr = process.communicate(stdin_text, timeout=timeout)
except BaseException:
    _kill_process_group(process)
    raise
```
- New private `_kill_process_group(process: subprocess.Popen[str]) -> None`:
  `os.killpg(process.pid, signal.SIGKILL)` with `ProcessLookupError` ignored, then
  `process.communicate()` to reap and drain pipes.
- Keep the outer `try` structure: `except subprocess.TimeoutExpired` (log
  `process timed out`, raise `ProcessTimeoutError`) and `except OSError` (Popen start
  failure → `ProcessStartError`) unchanged. `Popen` must sit inside the outer try so
  `OSError` is still caught; the inner try only wraps `communicate`.
- Build `ProcessResult` from `process.returncode`, `stdout`, `stderr`; drop `stdin_kwargs`.
- `start_new_session=True` appears exactly once in the file.
Check: `uv run pytest -q tests/test_process.py` green; probe
`uv run python /factory/dogfood-store/T-0013-2026-11-09-process-timeout-kills-only-ch/runs/02-discuss/probe_timeout.py` → rc 0.

## Step 2 — test for Step 1 (tests/test_process.py)
Add `test_run_timeout_kills_a_forked_helper_too` (place after
`test_run_timeout_kills_child_and_raises`): script
`sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; wait` run via `run(["sh","-c",script], ..., timeout=0.5)`;
assert `ProcessTimeoutError`, elapsed < 5s, then `wait_until(lambda: not is_alive(helper_pid))`
(helpers `wait_until`, `is_alive`, `read_pid` already exist lower in the file — move the
test below them or keep it after them). Also add
`test_run_puts_the_child_in_its_own_session`: script `ps -o sid= -p $$` is not portable —
instead `python -c` is unavailable in stub env; use
`sh -c 'cat /proc/$$/stat'` and assert field 6 (session id, after the `)` split: index 3)
equals the child pid (field 1) — i.e. the child leads its own session.
Check: `uv run pytest -q tests/test_process.py -k "helper or session"` → 2 passed.

## Step 3 — `StaleLockError` (src/code_factory/ports.py)
After `SourceControlError`, before `PushRejected`:
```python
class StaleLockError(SourceControlError):
    def __init__(self, operation: str, lock_path: str) -> None:
        super().__init__(
            operation,
            f"{lock_path} is left behind; remove it once no git process is running",
        )
        self.lock_path = lock_path
```
Check: `uv run mypy` clean.

## Step 4 — GitClient maps lock failures (src/code_factory/clients/git.py)
- Constant: `STALE_LOCK_PATTERN = re.compile(r"Unable to create '(.+?\.lock)': File exists")`.
- New method `_lock_error(self, operation: str, result: ProcessResult) -> StaleLockError | None`:
  search `result.stderr`; on match log
  `logger.warning("git lock file left behind", extra={"operation": f"git {operation}"})`
  and return `StaleLockError(f"git {operation}", redact(match.group(1), self._secrets))`;
  else `None`.
- `_failure`: `return self._lock_error(operation, result) or _error(operation, failure_detail(...))`.
- `push` generic branch: before `raise _error("push", detail)`, `lock = self._lock_error("push", result)`;
  `if lock is not None: raise lock`. Rejected-push branch stays first.
- `_remove_step` already ends in `self._failure` → covered.
- Import `StaleLockError` from `code_factory.ports`. Never touch the lock file.
Check: probe_lock.py → rc 0.

## Step 5 — tests for Step 4 (tests/test_git_client.py)
- `test_a_stale_index_lock_raises_stale_lock_error_and_keeps_the_file(repos, client)`:
  `lock = repos.worktree / git(repos.worktree, repos.env, "rev-parse", "--git-path", "index.lock")`
  (resolve if relative), `lock.touch()`, write a file, `client.commit_leftovers(...)` raises
  `StaleLockError`; assert `Path(error.lock_path).resolve() == lock.resolve()`,
  `error.operation == "git add"`, `lock.exists()`, and a `git lock file left behind` warning record.
- `test_a_stale_lock_on_push_raises_stale_lock_error`: use existing `failing_git` stub helper
  pattern (stub `git push` that prints `fatal: Unable to create '/x/.git/refs/heads/b.lock': File exists.`
  to stderr, exit 128) → `StaleLockError` with `lock_path == "/x/.git/refs/heads/b.lock"`.
  If `failing_git` cannot emit custom stderr, write the stub with `write_script` as other tests do.
- Assert `isinstance(error, SourceControlError)` in one of them.
Check: `uv run pytest -q tests/test_git_client.py -k stale_lock` → 2 passed.

## Step 6 — resolve debt item (docs)
- In `docs/tech_debt/active/2026-11-09-process-timeout-kills-only-child.md`: `Status: resolved`,
  add line `Resolved in: T-0013 commit "fix(process): kill the whole process group on timeout; type stale git locks"`
  after `Date:` (repo practice).
- `git mv` it to `docs/tech_debt/resolved/`.
- INDEX.md: delete the row at `## Active` (line 40), add
  `- [must] [Process timeout kills only the direct child](resolved/2026-11-09-process-timeout-kills-only-child.md)`
  at the top of `## Resolved`.
Check: acceptance checks 4 and 5 from the spec.

## Step 7 — gate
`make verify ; echo rc=$?` → rc=0; then rerun all six spec acceptance checks. Commit (one
commit, Conventional Commits, Co-Authored-By trailer). Do not commit `.code-factory/`.

Rollback: revert the single commit.
