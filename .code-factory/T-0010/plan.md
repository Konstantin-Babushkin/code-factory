# Plan T-0010: continue_rebase ignores intended conflict-marker lines

Spec: `.code-factory/T-0010/spec.md`. All code changes are in `src/code_factory/clients/git.py`
and `tests/test_git_client.py`. Make one commit for the fix, its tests, and the debt-file
move.

## Step 1: pure marker functions (git.py, module level)

- Add `from collections import Counter` and `DEFAULT_MARKER_SIZE = 7`. Replace
  `CONFLICT_MARKERS` with `MARKER_CHARS = ("<", ">")`.
- `_marker_lines(text: str, size: int) -> Counter[str]`: for each line of
  `text.splitlines()`, count it when, for some `c` in `MARKER_CHARS`, the line equals
  `c * size` or starts with `c * size + " "`.
- `_marker_size(value: str) -> int`: return `int(value)` when `value.isdigit()` and
  `int(value) > 0`. Otherwise return `DEFAULT_MARKER_SIZE`.
- `_has_unexplained_markers(current: Counter[str], baselines: Sequence[Counter[str]]) -> bool`:
  true when there is a `line, n` in `current` with
  `n > max((b[line] for b in baselines), default=0)`.

Check: the table tests from step 4 pass for these three functions.

## Step 2: git reads (GitClient private methods)

- `_marker_size_of(worktree, name) -> int`: run
  `["check-attr", "-z", "conflict-marker-size", "--", name]`. A non-zero exit raises
  `self._failure("check-attr", r)`. Split the output on `\0`. The fields are
  `path, attr, value, ...`. Pass field `[2]` to `_marker_size`. If fewer than 3 fields come
  back, raise `_error("check-attr", "unreadable output")`.
- `_rebase_head_exists(worktree) -> bool`: run
  `["rev-parse", "--verify", "--quiet", "REBASE_HEAD"]`. Exit 0 means True, exit 1 means
  False, and any other exit raises `self._failure`.
- `_blob_text(worktree, rev, name) -> str`: run `["cat-file", "-e", f"{rev}:{name}"]`. A
  non-zero exit means the path is absent, so return `""`. Then run
  `["show", f"{rev}:{name}"]`. A non-zero exit raises `self._failure("show", r)`. Otherwise
  return the stdout, which `process.run` already decodes with `errors="replace"`.

Check: `uv run pytest -q tests/test_git_client.py` still passes.

## Step 3: wire it into continue_rebase

- Replace `_has_markers(path)` with `_has_new_markers(worktree, name) -> bool`:
  1. If `worktree / name` is not a file, return False. Otherwise read it with
     `encoding="utf-8", errors="replace"`.
  2. `size = self._marker_size_of(worktree, name)`, then
     `current = _marker_lines(text, size)`. If `current` is empty, return False. This skips
     the baseline git calls.
  3. `revs = ("HEAD", "REBASE_HEAD")` when `_rebase_head_exists`. Otherwise use
     `("HEAD",)` and `logger.warning("rebase head missing")`.
  4. Return
     `_has_unexplained_markers(current, [_marker_lines(self._blob_text(worktree, r, name), size) for r in revs])`.
- In `continue_rebase`, change only the comprehension to
  `self._has_new_markers(worktree, name)`. Leave the candidates, the log line, the staging
  and `rebase --continue` as they are.
- Delete `_has_markers` and `CONFLICT_MARKERS`. Run `grep -n CONFLICT_MARKERS -r src tests`
  and confirm it finds nothing.

Check: `for i in 1 2 3 4 5; do bash .code-factory/T-0010/checks/c$i.sh; done` prints
ADDED FILE KEPT, EDITED FILE KEPT, LEFTOVER CAUGHT, MARKER SIZE HONORED, NEW MARKER CAUGHT.

## Step 4: tests (tests/test_git_client.py)

Import `Counter` and the pure functions from `code_factory.clients.git`.

- Table tests (`pytest.mark.parametrize`):
  - `_marker_lines` cases:
    - `"<<<<<<< HEAD"` with size 7 counts.
    - `"<<<<<<<"` alone counts.
    - `">>>>>>> abc (msg)"` counts.
    - `"<<<<<<<<"` (8 chars) does not count at size 7.
    - `"<<<<<<<x"` does not count.
    - `"======="` and `"|||||||"` do not count.
    - `"<<<<<<<<<< HEAD"` counts at size 10 but not at size 7.
    - `"<<<<<<< x\r\n"` counts once.
  - `_marker_size` cases: `"10"` → 10, `"unspecified"` → 7, `"unset"` → 7, `"set"` → 7,
    `"0"` → 7, `""` → 7.
  - `_has_unexplained_markers` cases:
    - empty current → False.
    - The line occurs in one baseline at the same count → False.
    - A count above the max baseline → True.
    - A line in neither baseline → True.
    - No baselines and a non-empty current → True.
- Real-git tests that mirror the checks, using the `repos` / `client` fixtures and
  `branch_commit_conflicting_on_a`:
  - `test_continue_keeps_intended_markers_in_a_file_the_commit_adds` (c1).
  - `test_continue_keeps_intended_markers_in_a_file_head_already_has` (c2).
  - `test_continue_refuses_staged_leftover_markers_in_a_file_with_intended_markers` (c3).
    Assert `Conflict`, the rebase still in progress, and HEAD unchanged.
  - `test_continue_honors_conflict_marker_size` (c4). Use a `.gitattributes` with
    `a.txt conflict-marker-size=10`.
  - `test_continue_refuses_a_new_marker_line_from_neither_side` (c5).
  - `test_continue_without_rebase_head_uses_head_only_and_warns`. Set up a conflict on
    `a.txt` where the branch commit adds `docs/merge.md` with markers. Then use a wrapper
    script (the `write_script` pattern from `failing_git`) that makes
    `rev-parse --verify --quiet REBASE_HEAD` exit 1. Expect
    `Conflict(("docs/merge.md",))`, because the file is not in HEAD, and a
    `"rebase head missing"` warning in `caplog`.
- Every existing test stays unchanged.

Check: `uv run pytest -q tests/test_git_client.py 2>&1 | tail -1` contains " passed" and no
"failed".

## Step 5: resolve the debt item

- Edit `docs/tech_debt/active/2026-11-09-marker-scan-flags-intended-marker-lines.md`:
  - set `Status: resolved`;
  - add `Resolved in: T-0010 commit "fix(git): ignore conflict-marker lines either side of the pick already has"`
    after the `Status` line. Other resolved items use the same commit-message form,
    because a commit cannot contain its own sha.
- `git mv` the file to `docs/tech_debt/resolved/`.
- In `docs/tech_debt/INDEX.md`, delete the row from `## Active` (line 46) and add it at the
  top of `## Resolved` with the link pointing to `resolved/...`.

Check:
`grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-marker-scan-flags-intended-marker-lines.md; test ! -e docs/tech_debt/active/2026-11-09-marker-scan-flags-intended-marker-lines.md && echo MOVED`
prints `1` then `MOVED`.

## Step 6: gate and commit

- Run `make verify` and get exit 0 (ruff, format, mypy strict, import-linter, marker scan,
  pytest). Run `uv run ruff format` if the format check fails.
- Commit everything as one Conventional Commit:
  `fix(git): ignore conflict-marker lines either side of the pick already has`.

## Acceptance coverage

| Check | Step |
|---|---|
| c1–c5 | 3 (and 4 for the matching tests) |
| pytest test_git_client | 4 |
| debt moved | 5 |
| make verify | 6 |
