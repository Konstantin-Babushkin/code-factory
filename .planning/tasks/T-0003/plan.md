# T-0003 plan

Spec: runs/02-discuss/spec_file-spec.md. One commit: `fix(git): stage replayed-commit paths via NUL stdin and reject non-UTF-8 names`.
Do NOT commit `.planning/tasks/` (task scratch, untracked).

## Step 1 — `_run` passes stdin (src/code_factory/clients/git.py)
Add keyword `stdin_text: str | None = None` to `GitClient._run`; forward it to
`process.run(..., stdin_text=stdin_text)` (already supported, UTF-8 text mode).
Check: `uv run mypy` clean.

## Step 2 — shared NUL path parser + unsupported-path error
Add module-level `UNSUPPORTED_PATH = "unsupported path"` and
`REPLACEMENT_CHAR = "�"`. Add method `_paths(self, result: ProcessResult) -> tuple[str, ...]`
(or module function taking stdout):
- names = `[n for n in stdout.split("\0") if n]`
- undecodable = `[n for n in names if REPLACEMENT_CHAR in n]`
- if undecodable: `logger.warning("git path not utf-8", extra={"count": len(undecodable)})`
  then `raise _error("diff", f"{UNSUPPORTED_PATH}: {undecodable[0]!r}")`
- return `tuple(names)`
Rewrite:
- `_unmerged`: argv `["diff", "--name-only", "-z", "--diff-filter=U"]`; keep returncode
  check; return `tuple(sorted(set(self._paths(...))))`.
- `_staged`: same argv as today; return `self._paths(...)`. Keep its deletion comment.
Check: existing `uv run pytest tests/test_git_client.py -q` still green.

## Step 3 — stage via stdin in `continue_rebase`
Replace `["add", "-A", "--", *candidates]` with
`["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"]`,
`stdin_text="\0".join(candidates)`. Rest of `continue_rebase` unchanged (candidate set,
marker scan, `if candidates:` guard). The `failing_git` stub still matches `add -A`.
Check: spec acceptance check 3 prints `STAGING-OK`.

## Step 4 — tests (tests/test_git_client.py), exact names
Place after `test_continue_after_a_commit_that_deletes_another_file_finishes_the_rebase`.
Use existing helpers `make_repos`/`commit_file`/`make_conflict`/`git`; add `import os` only if missing (it is present).
1. `test_continue_stages_a_renamed_file_from_the_replayed_commit`: in worktree
   `commit_file(... "old.txt", "x\n", "feat: add old")`; `git mv old.txt new.txt`; write
   `a.txt` = "branch\ntwo\n"; `git add -A`; commit. `commit_file(checkout, "a.txt", "main\ntwo\n")`.
   `client.rebase` -> Conflict(("a.txt",)); resolve a.txt "merged\ntwo\n"; `continue_rebase`
   == Clean(); `git ls-tree --name-only HEAD` contains `new.txt`, not `old.txt`.
2. `test_continue_stages_non_ascii_space_and_binary_paths`: same shape; branch commit adds
   `café.txt`, `with space.txt`, `g[1].txt` (text) and `bin.dat` (`write_bytes(b"\x00\x01\xff\x00")`)
   + edits a.txt. After resolve -> Clean(); `git ls-tree -r -z --name-only HEAD` split on NUL
   contains all four names.
3. `test_conflict_on_a_non_ascii_file_reports_the_real_name`: `make_conflict(repos, "café.txt")`;
   `client.rebase` == Conflict(files=("café.txt",)); `client.continue_rebase` ==
   Conflict(files=("café.txt",)).
4. `test_continue_raises_on_an_undecodable_path`: branch commit adds
   `repos.worktree / os.fsdecode(b"bad\xff.txt")` + edits a.txt; base edits a.txt; rebase;
   resolve a.txt; `pytest.raises(SourceControlError, match="unsupported path")` around
   `continue_rebase`; then `client.rebase_in_progress(repos.worktree)` is True.
Check: spec acceptance check 1 -> `4 passed`.

## Step 5 — resolve both debt items (same commit)
For `2026-11-09-continue-rebase-scans-whole-replayed-commit.md` and
`2026-11-09-git-unmerged-paths-quoted.md`: set `Status: resolved`, add line
`Resolved in: T-0003 commit "fix(git): stage replayed-commit paths via NUL stdin and reject non-UTF-8 names"`
under Status, `git mv` to `docs/tech_debt/resolved/`, move both INDEX rows from `## Active`
to `## Resolved` with link prefix `resolved/`.
Check: spec acceptance check 4 prints both `OK` lines.

## Step 6 — gate
`make verify` -> exit 0 (spec check 5); run spec check 2 (inline script) -> the four expected lines.
Then commit (Conventional Commit, attribution trailer).

## Rollback
Single commit; `git revert <sha>` restores old staging and both debt files.
