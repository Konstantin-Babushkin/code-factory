# Spec T-0007: strict branch guard for GitClient push and clean_up

Backlog item: `docs/tech_debt/active/2026-11-09-git-ref-guard-allows-refspecs.md`

## Goal

`GitClient.push` and `GitClient.clean_up` (`src/code_factory/clients/git.py`) must refuse,
before any git process starts, any `branch` that is not a plain factory branch name. The
error must say `invalid branch`. `push` must send an explicit
`refs/heads/<b>:refs/heads/<b>` refspec, so the value can never act as a `src:dst` pair.

Today `_ref` (git.py, end of file) rejects only `""` and a leading `-`. With a missing
worktree, `clean_up(checkout, gone, "main")` gets through to `git branch -D main` and
`git push origin --delete main`. Only git's "branch is checked out" refusal stops it, and
that refusal does not cover the remote delete when the checkout is on another branch.

## Design (what the implementer builds)

1. New module-level function in `git.py`, next to `_error`:
   `_branch(value: str, operation: str) -> None`. It raises
   `_error(operation, f"invalid branch: {value!r}")` unless **all** of these hold:
   - `value` fully matches `cf(/[A-Za-z0-9_][A-Za-z0-9._-]*)+`. That means a `cf/` prefix,
     then one or more `/`-separated components, each starting with an alphanumeric or `_`.
     So there is no `:`, whitespace, `~ ^ ? * [ \ @ {`, leading `-`/`+`/`.`, empty
     component, or trailing `/`.
   - `".." not in value`
   - `value` does not end with `.` or `.lock`.
   It is a pure check with no subprocess call.
2. `push` calls `_branch(branch, "push")` in place of `self._ref(branch, "push")`.
   `clean_up` calls `_branch(branch, "clean up")` in place of `self._ref(...)`. The check
   stays the first statement, before `_require_head_on` / `_bound_worktree`.
3. `push` argv becomes
   `["push", "--force-with-lease", REMOTE, f"refs/heads/{branch}:refs/heads/{branch}"]`.
   `PushRejected` handling and the log lines stay unchanged. A prototype confirmed that
   `--force-with-lease` with the full refspec still creates, force-updates, and rejects on a
   lost lease: all existing push tests pass.
4. `_ref` stays as it is for the other callers (`fetch_base`, `list_files_at_ref`,
   `read_file_at_ref`, `rebase`, `diff_stat`). Those take base refs and SHAs, which the
   `cf/` rule would wrongly reject.
5. `uv run pytest -q tests/test_git_client.py 2>&1 | tail -1 -> expected: a line containing " passed" and not containing "failed"`
   - Update `test_push_rejects_an_option_like_branch_before_running_git` and
     `test_clean_up_rejects_an_option_like_branch_before_running_git` to
     `match="invalid branch"`.
   - Add a parametrized table test of rejected names (at least `main`,
     `HEAD:refs/heads/main`, `cf/a:b`, `cf/a..b`, `cf/a b`, `cf/a/`, `cf/`,
     `refs/heads/cf/a`, `cf/a.lock`) for both `push` and `clean_up`. Each must raise
     `invalid branch` and leave the repo unchanged (worktree exists, local and remote
     branches intact).
   - Add a test that the push argv carries the full refspec, or an equivalent observable
     assertion.
   - Add a test that `clean_up(checkout, <unregistered path>, "main")` raises and `main`
     survives locally and on origin.
6. `grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-09-git-ref-guard-allows-refspecs.md; test ! -e docs/tech_debt/active/2026-11-09-git-ref-guard-allows-refspecs.md && echo MOVED -> expected: two lines, 1 then MOVED`
   `AgentStage` session cleanup, `publish_pr`) already log it, so no new log is needed.
7. `make verify; echo EXIT=$? -> expected: last line EXIT=0`
   `Resolved in: <sha>`, `git mv` the item to `docs/tech_debt/resolved/`, and move its
   `docs/tech_debt/INDEX.md` row to Resolved.

## Non-goals

- No change to `_ref` or to the five non-branch methods.
- No change to `clean_up`'s `git push origin --delete <branch>` form. Short name is kept:
  with `refs/heads/<b>`, a local bare remote reports a missing ref as success with a
  warning, not as `remote ref does not exist`. That would change the tolerated-gone path,
  and GitHub's behaviour there is unverified.
- No change to the caller guards (`stages/branches.py` `checked_task_branch` /
  `checked_session_branch`) or to the branch naming scheme `cf/<id>-<slug>[-<run_dir>]`.
- No shelling out to `git check-ref-format`. The rule is a pure regex.

## Acceptance checks

Run from the repo root (task worktree). Each script lives in `.code-factory/T-0007/checks/` and
is copied in full below.

1. `bash .code-factory/T-0007/checks/c1.sh -> expected: last line is exactly ALL REJECTED`
2. `bash .code-factory/T-0007/checks/c2.sh -> expected: ALL ACCEPTED`
3. `bash .code-factory/T-0007/checks/c3.sh -> expected: REFSPEC OK`
4. `bash .code-factory/T-0007/checks/c4.sh -> expected: MAIN KEPT`
5. `uv run pytest -q tests/test_git_client.py 2>&1 | tail -1 -> expected: a line containing " passed" and not containing "failed"`
6. `grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-09-git-ref-guard-allows-refspecs.md; test ! -e docs/tech_debt/active/2026-11-09-git-ref-guard-allows-refspecs.md && echo MOVED -> expected: two lines, 1 then MOVED`
7. `make verify; echo EXIT=$? -> expected: last line EXIT=0`

## Open questions

None blocking.

## Check scripts

### c1.sh

```bash
uv run python -c '
from pathlib import Path
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
c = GitClient(("/nonexistent/git",), env={}, timeout_seconds=5)
bad = ["main", "HEAD:refs/heads/main", "a:b", "cf/a:b", "cf/a..b", "cf/a b", "cf/a\tb", "cf/a/", "cf/", "cf//a", "cf/a.lock", "cf/a.", "cf/a@{1}", "cf/a~1", "cf/a^", "cf/a?", "cf/a*", "cf/a[", "cf/a\\b", "refs/heads/cf/a", "-x", "", "+cf/a"]
ok = True
for name in bad:
    for op, call in (("push", lambda n: c.push(Path("/tmp"), n)), ("clean_up", lambda n: c.clean_up(Path("/tmp"), Path("/tmp/x"), n))):
        try:
            call(name)
            print("NOT REJECTED", op, repr(name)); ok = False
        except SourceControlError as e:
            if "invalid branch" not in str(e):
                print("WRONG ERROR", op, repr(name), e); ok = False
print("ALL REJECTED" if ok else "FAILED")
' 2>/dev/null | tail -1
```

### c2.sh

```bash
uv run python -c '
from pathlib import Path
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
c = GitClient(("/nonexistent/git",), env={}, timeout_seconds=5)
good = ["cf/T-0001", "cf/T-0007-2026-11-09-git-ref-guard-allows-refspecs", "cf/T-0007-2026-11-09-git-ref-guard-allows-refspecs-01-discuss", "cf/T-0012-a.b_c"]
ok = True
for name in good:
    for op, call in (("push", lambda n: c.push(Path("/tmp"), n)), ("clean_up", lambda n: c.clean_up(Path("/tmp"), Path("/tmp/x"), n))):
        try:
            call(name)
        except SourceControlError as e:
            if "cannot start git" not in str(e):
                print("GUARD BLOCKED", op, repr(name), e); ok = False
print("ALL ACCEPTED" if ok else "FAILED")
' 2>/dev/null | tail -1
```

### c3.sh

```bash
PYTHONPATH=tests uv run python -c '
import tempfile
from pathlib import Path
from gitrepos import BRANCH, commit_file, git, make_repos
from code_factory.clients.git import GitClient
tmp = Path(tempfile.mkdtemp())
repos = make_repos(tmp)
log = tmp / "argv.log"
wrapper = ("sh", "-c", "printf \"%s\\n\" \"$*\" >> \"$ARGV_LOG\"; exec git \"$@\"", "git")
c = GitClient(wrapper, env={**repos.env, "ARGV_LOG": str(log)}, timeout_seconds=30)
commit_file(repos.worktree, repos.env, "b.txt", "x\n", "feat: b")
c.push(repos.worktree, BRANCH)
pushes = [l for l in log.read_text().splitlines() if " push " in l]
remote = git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", BRANCH)
head = git(repos.worktree, repos.env, "rev-parse", "HEAD")
expected = "push --force-with-lease origin refs/heads/cf/T-0001:refs/heads/cf/T-0001"
print("REFSPEC OK" if any(l.endswith(expected) for l in pushes) and remote.split()[0] == head else f"FAILED {pushes} {remote}")
' 2>/dev/null | tail -1
```

### c4.sh

```bash
PYTHONPATH=tests uv run python -c '
import tempfile
from pathlib import Path
from gitrepos import git, make_repos
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
repos = make_repos(Path(tempfile.mkdtemp()))
c = GitClient(("git",), env=repos.env, timeout_seconds=30)
try:
    c.clean_up(repos.checkout, repos.checkout.parent / "gone", "main")
    print("FAILED: no error")
except SourceControlError as e:
    local = git(repos.checkout, repos.env, "branch", "--list", "main")
    remote = git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", "main")
    print("MAIN KEPT" if "invalid branch" in str(e) and local and remote else f"FAILED {e} {local!r} {remote!r}")
' 2>/dev/null | tail -1
```
