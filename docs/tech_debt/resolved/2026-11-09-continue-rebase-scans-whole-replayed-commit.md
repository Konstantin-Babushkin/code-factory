# continue_rebase scan and staging cover every path of the replayed commit

Severity: must
Effort: low
Status: resolved
Resolved in: T-0003 commit "fix(git): stage replayed-commit paths via NUL stdin and reject non-UTF-8 names"
Date: 2026-11-09
Source: gap-closure re-review of 3a8b61c..c2396f9 (WR-02)
Related files:
- src/code_factory/clients/git.py:90-99 (`continue_rebase`)
- src/code_factory/clients/git.py:197-204 (`_staged`)
- tests/test_git_client.py

## Context
`git diff --cached` during a rebase stop lists every file of the replayed commit, not only the resolved ones. The 02-08 WR-03 fix feeds all of them to the marker scan and to one `git add -A -- <paths>` argv. `run()` decodes with `errors="replace"`, so a non-UTF-8 path becomes U+FFFD and the `git add` fails with a pathspec error. A commit touching tens of thousands of files can hit E2BIG. `_unmerged` (no `-z`) returns quoted non-ASCII names while `_staged` returns raw ones, so both spellings reach `git add` (overlaps git-unmerged-paths-quoted). Tests cover a staged deletion only: no rename, space, non-ASCII or binary case.

## Why it matters
One such path in any replayed commit wedges the rebase mid-flight with `GitError`, even when that commit has no conflict.

## Next step
Revisit when `continue_rebase` gets its first runtime caller (Phase 3/4 rebase stage). Fix: parse `_unmerged` with `-z`, stage via `git add -A --pathspec-from-file=- --pathspec-file-nul`, raise an explicit `GitError("unsupported path")` for undecodable paths, add rename and non-ASCII tests.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
