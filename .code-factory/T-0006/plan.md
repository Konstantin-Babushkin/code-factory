# T-0006 plan — `clean_up` refuses while the worktree remains

Spec: `.code-factory/T-0006/spec.md`. One commit, one file of code
(`src/code_factory/clients/git.py`), tests in `tests/test_git_client.py`, debt docs.
Commit message: `fix(git): refuse clean_up while the worktree path remains`.

## Step 1 — narrow the gone marker

File: `src/code_factory/clients/git.py:32`

```python
WORKTREE_GONE_MARKERS = ("is not a working tree",)
```

Leave `BRANCH_GONE_MARKERS` and `REMOTE_BRANCH_GONE_MARKERS` as they are.

Check: `uv run python <PROBE> enoent-remove` → `gone_log=False` (full line correct only
after step 3).

## Step 2 — refuse an unregistered directory that exists, before any removal

File: `git.py`, `clean_up`, the `_bound_worktree(...) is None` branch.

```python
if self._bound_worktree(checkout, worktree, branch) is None:
    if worktree.exists():
        logger.warning(
            "worktree path is not a registered worktree",
            extra={"branch": branch, "path": str(worktree)},
        )
        raise _error(CLEAN_UP_OPERATION, f"{worktree} is not a registered worktree")
    logger.info("worktree already gone", extra={"branch": branch, "path": str(worktree)})
else:
    ...  # unchanged worktree remove step
```

Never delete that directory. Unregistered-and-absent keeps today's behaviour.

Check: `uv run python <PROBE> stranger` →
`raised=True kept=True branch=True remote=True branch_delete_run=False removed_log=False`.

## Step 3 — post-condition after remove/prune, before `branch -D`

File: `git.py`, `clean_up`, directly after the `worktree prune` step and before the
`branch delete` step. Add one private method so `clean_up` reads as steps:

```python
def _require_worktree_gone(self, checkout: Path, worktree: Path, branch: str) -> None:
    if not worktree.exists() and self._bound_worktree(checkout, worktree, branch) is None:
        return
    logger.warning(
        "worktree still present after removal",
        extra={"branch": branch, "path": str(worktree)},
    )
    raise _error(CLEAN_UP_OPERATION, f"{worktree} still present after worktree remove")
```

`_bound_worktree` re-lists worktrees; if it raises (main worktree / other branch) that
error propagates, which is also a refusal — fine. `Path.exists()` follows symlinks, so
the symlinked-path test still passes (dangling link → `False`).

`task git state removed` stays the last line of `clean_up`, reached only after every step.

Checks: `<PROBE> noop-remove`, `<PROBE> marker-present` →
`raised=True exists=True branch=True branch_delete_run=False removed_log=False`;
`<PROBE> enoent-remove` →
`raised=True exists=True branch_delete_run=False removed_log=False gone_log=False`;
`<PROBE> race-gone`, `normal`, `deleted-dir`, `wrong-checkout` → spec lines unchanged
(they already pass today; confirm no regression).

## Step 4 — tests

File: `tests/test_git_client.py`. Reuse `write_script` (already imported) for a
wrapper like `failing_git`. Add a helper next to `failing_git`:

```python
def faking_worktree_remove(env, directory, stderr: str, exit_code: int) -> GitClient:
    # wrapper: for "worktree remove" print stderr, exit exit_code, do nothing; else exec git
```

Write it typed (`env: dict[str, str]`, `directory: Path`) for mypy strict.

New tests (names contain `clean_up` so `-k clean_up` selects them):

1. `test_clean_up_refuses_an_unregistered_directory_and_keeps_both_branches` — branch
   `BRANCH` freed first: `git worktree remove --force repos.worktree`, `push` was done
   before that; then a stranger dir with `keep.txt` at `repos.worktree`'s path. Expect
   `SourceControlError` matching `not a registered worktree`; `keep.txt` exists; local
   branch listed; `remote_branches(repos) != ""`; caplog has no `task git state removed`.
   (Push from the worktree before removing it, since `push` needs a checked-out head.)
2. `test_clean_up_refuses_when_worktree_remove_leaves_the_directory` — wrapper with
   `exit_code=0`, empty stderr. Expect `match="still present"`; `repos.worktree.exists()`;
   local branch still listed; no `task git state removed` log.
3. `test_clean_up_refuses_a_not_a_working_tree_reply_while_the_directory_exists` — wrapper
   stderr `fatal: '<path>' is not a working tree`, exit 128. Same assertions as 2.
4. `test_clean_up_does_not_treat_no_such_file_as_gone` — wrapper stderr
   `fatal: cannot change to '<path>': No such file or directory`, exit 128. Expect
   `SourceControlError`; `repos.worktree.exists()`; caplog has no `git state already gone`.
   (It raises from the remove step itself — `match="worktree remove"`.)

Update `test_clean_up_never_removes_a_directory_git_does_not_know_as_a_worktree`
(`tests/test_git_client.py:532`): change `match="branch delete"` to
`match="not a registered worktree"`; keep its other asserts.

All other `clean_up` tests stay as they are and must pass.

Check: `uv run pytest tests/test_git_client.py -q -k clean_up` → exit 0, ≥ 15 passed
(today 16; after: 20).

## Step 5 — resolve the debt item (same commit)

1. Edit `docs/tech_debt/active/2026-11-09-git-clean-up-broad-gone-markers.md`:
   `Status: active` → `Status: resolved`; add below it
   `Resolved in: T-0006 commit "fix(git): refuse clean_up while the worktree path remains"`
   (repo practice quotes the commit subject; the sha isn't known inside its own commit).
2. `git mv docs/tech_debt/active/2026-11-09-git-clean-up-broad-gone-markers.md docs/tech_debt/resolved/`
3. `docs/tech_debt/INDEX.md`: delete the row under `## Active`; add under `## Resolved`
   (top of list):
   `- [must] [\`clean_up\` treats broad errors as already gone](resolved/2026-11-09-git-clean-up-broad-gone-markers.md)`

Check: the spec's four-line debt check → `moved`, `1`, `0`, `1`.

## Step 6 — gate

`make verify` → exit 0, pytest summary passed with no failures. Then run all eight probe
scenarios and compare each to the spec line.

## Notes

- Do not touch `tick.py`, `stages/agent.py`, `ports.py`, `tests/fakes.py`.
- Do not add the probe script to the repo (it fails ruff E501 and lives in the task store).
- `.code-factory/T-0006/` holds spec/plan artifacts; leave it alone.
- Rollback: revert the single commit.
