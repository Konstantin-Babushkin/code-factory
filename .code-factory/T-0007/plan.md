# Plan T-0007: strict branch guard for GitClient push and clean_up

Spec: `.code-factory/T-0007/spec.md`. All code changes are in `src/code_factory/clients/git.py`
and `tests/test_git_client.py`. Work goes in one commit:
`fix(git): refuse non-factory branches in push and clean_up`.

## Step 1: add `_branch` guard (git.py)

- Add `import re`.
- Next to `REMOTE`, add
  `BRANCH_PATTERN = re.compile(r"cf(/[A-Za-z0-9_][A-Za-z0-9._-]*)+")`.
- Add a module-level function after `_error`:
  ```python
  def _branch(value: str, operation: str) -> None:
      is_plain = (
          BRANCH_PATTERN.fullmatch(value) is not None
          and ".." not in value
          and not value.endswith((".", ".lock"))
      )
      if not is_plain:
          raise _error(operation, f"invalid branch: {value!r}")
  ```
  Positive boolean name, per the coding values.
- Check: `bash .code-factory/T-0007/checks/c2.sh` -> `ALL ACCEPTED` (the guard isn't wired
  yet, so this only proves nothing breaks).

## Step 2: wire it into push and clean_up (git.py)

- `push`: change `self._ref(branch, "push")` to `_branch(branch, "push")`. It stays the
  first statement.
- `clean_up`: change `self._ref(branch, "clean up")` to `_branch(branch, "clean up")`. It
  stays the first statement.
- Leave `_ref` and its other callers untouched.
- Check: `c1.sh` -> `ALL REJECTED`, `c2.sh` -> `ALL ACCEPTED`, `c4.sh` -> `MAIN KEPT`.

## Step 3: explicit push refspec (git.py)

- In `push`, change the argv to
  `["push", "--force-with-lease", REMOTE, f"refs/heads/{branch}:refs/heads/{branch}"]`.
- Leave `PushRejected` handling, the log lines, and clean_up's `push --delete <branch>`
  as they are.
- Check: `c3.sh` -> `REFSPEC OK`. The existing push/lease tests still pass.

## Step 4: tests (tests/test_git_client.py)

- Change `match="invalid ref"` to `match="invalid branch"` in
  `test_push_rejects_an_option_like_branch_before_running_git` and
  `test_clean_up_rejects_an_option_like_branch_before_running_git`.
- Add `INVALID_BRANCHES = ["main", "HEAD:refs/heads/main", "cf/a:b", "cf/a..b", "cf/a b",
  "cf/a/", "cf/", "refs/heads/cf/a", "cf/a.lock"]` and two parametrized tests:
  - `test_push_refuses_a_non_factory_branch_and_leaves_the_remote_alone`: raises
    `invalid branch`; `remote_branches(repos) == ""` and origin `main` is unchanged
    (`git ls-remote --heads origin main` is the same before and after).
  - `test_clean_up_refuses_a_non_factory_branch_and_deletes_nothing`: raises
    `invalid branch`; `repos.worktree.exists()`, and `git branch --list main BRANCH` still
    lists both.
- `test_clean_up_of_main_through_an_unregistered_path_keeps_main`: first
  `client.push(repos.worktree, BRANCH)` so the remote is populated, then
  `clean_up(repos.checkout, repos.checkout.parent / "gone", "main")` raises
  `invalid branch`, and `main` exists locally and in `ls-remote --heads origin main`.
- `test_push_sends_an_explicit_refs_heads_refspec`: build a `GitClient` whose argv prefix
  is a logging `sh -c` wrapper, as in check c3 (or reuse `stubs.write_script` if that's
  simpler). After `push`, the logged push argv ends with
  `refs/heads/cf/T-0001:refs/heads/cf/T-0001`.
- Check: `uv run pytest -q tests/test_git_client.py 2>&1 | tail -1` shows passed, not failed.

## Step 5: resolve the debt item (same commit)

- `git mv docs/tech_debt/active/2026-11-09-git-ref-guard-allows-refspecs.md docs/tech_debt/resolved/`
- In the moved file, set `Status: resolved` and add a line under it:
  `Resolved in: fix(git): refuse non-factory branches in push and clean_up`. A commit
  can't contain its own sha; this follows the existing resolved items, which cite the
  commit subject.
- `docs/tech_debt/INDEX.md`: move the row
  `- [must] [GitClient \`_ref\` blocks only a leading dash](...)` from Active to the top of
  Resolved, and change the path to `resolved/...`.
- Check: c6 command -> `1` then `MOVED`.

## Step 6: gate

- `make verify; echo EXIT=$?` -> `EXIT=0`.
- Re-run c1–c4 from the repo root; each prints its exact expected line.
- Commit (Conventional Commits message, with the attribution trailer). Don't commit
  `.code-factory/T-0007/` unless the runner expects it.

## Rollback

There's a single commit: `git revert <sha>` restores the old guard, refspec and debt
location. Git and task state are left as they were (no data migration).
