# T-0013 spec — a git timeout kills the whole process group; a leftover lock is a typed error

Source: `docs/tech_debt/active/2026-11-09-process-timeout-kills-only-child.md` (Severity: must).

## Why now
The trigger fired: `tick` already runs git rebase / push / commit through `GitClient`
(`stages/rebase.py`, `tick.py`, `stages/agent.py`), all via `process.run`.

## Current behaviour (verified)
- `process.run` (`src/code_factory/process.py:44`) uses `subprocess.run(timeout=...)`. On
  timeout only the direct child gets SIGKILL. A helper it forked (`git-remote-https`, `ssh`)
  keeps running. Probe: `probe_timeout.py` prints `helper dead: False` on current code.
- A killed git can leave `.git/index.lock`. The next git command fails with
  `fatal: Unable to create '<repo>/.git/index.lock': File exists.` (git 2.39.5, exit 128),
  which `GitClient._failure` turns into a plain `SourceControlError` with that text.

## Goal
1. `process.run` starts the child in its own session (`start_new_session=True`). On timeout
   it sends SIGKILL to the whole process group (`os.killpg(pid, SIGKILL)`; a
   `ProcessLookupError` is ignored), reaps the child, logs the existing
   `process timed out` warning and raises `ProcessTimeoutError` as today. Any other
   exception escaping the wait (e.g. `KeyboardInterrupt`) also kills the group, then
   re-raises. Signature, `ProcessResult`, stdin/env/cwd/encoding behaviour unchanged.
2. New `StaleLockError(SourceControlError)` in `src/code_factory/ports.py` with attribute
   `lock_path: str` (the path git names). `operation` keeps the `git <op>` form.
3. `GitClient` raises `StaleLockError` instead of a plain `SourceControlError` whenever a
   failed git command's stderr matches `Unable to create '<path>.lock': File exists`
   (any `*.lock`, e.g. index.lock or a ref lock). This covers every path built by
   `_failure` and push's generic failure branch. It logs a warning
   `git lock file left behind` with `operation` extra (no stderr text). It never deletes
   the lock (destructive; a live git may own it). The message tells the operator to
   remove the file once no git process runs.
4. Tests: `tests/test_process.py` — timeout kills a forked helper whose stdout is
   redirected away (use the `/proc` `is_alive` helper already there); `tests/test_git_client.py`
   — a stale `index.lock` gives `StaleLockError` with the right `lock_path` and the lock
   file still exists. Existing tests keep passing.
5. Resolve the debt item in the same commit: `Status: resolved`, `Resolved in:` line
   (repo practice: commit subject text), `git mv` to `docs/tech_debt/resolved/`, move the
   INDEX row from `## Active` to `## Resolved` with a `resolved/` link.

Callers already catch `SourceControlError`; the subclass needs no caller change.
Rollback: revert the commit (changes confined to process.py, ports.py, git.py, tests, docs).

## Non-goals
- `run_attached` (operator/daemon, terminal-attached): a new session would cut it off from
  Ctrl-C; leave as is.
- `spawn_detached` / `kill_group`: already group-based.
- Auto-removing stale locks, or retrying on them.
- Killing helpers left behind by a child that exits normally (no timeout).
- Changing timeouts or the `SourceControl` port signature / `tests/fakes.py`.

## Acceptance checks
See report.json. Probes live in /factory/dogfood-store/T-0013-2026-11-09-process-timeout-kills-only-ch/runs/02-discuss: `probe_timeout.py`, `probe_lock.py`.
