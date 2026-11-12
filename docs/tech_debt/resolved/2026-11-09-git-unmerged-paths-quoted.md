# Unmerged paths with non-ASCII names come back quoted

Severity: must
Effort: low
Status: resolved
Resolved in: T-0003 commit "fix(git): stage replayed-commit paths via NUL stdin and reject non-UTF-8 names"
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md WR-02), filed by plan 02-08
Related files:
- src/code_factory/clients/git.py:191 (`_unmerged`)

## Context
`_unmerged` runs `diff --name-only --diff-filter=U` without `-z`, so a conflict on `café.txt` comes back as a quoted octal escape. `Conflict.files` then hands the agent a wrong path, the marker check skips it (the path does not exist) and `git add -A` fails with a pathspec error. Plan 02-08's `_staged` already parses with `-z`.

Seen again 2026-11-10: 03-REVIEW WR-11 (part 1): `_unmerged` still uses `git diff --name-only` without `-z` after the Phase 3 rebase executor landed; a quoted path makes `_has_markers` return False and the file counts as resolved.

## Why it matters
The rebase wedges in progress with a `GitError` and the agent is told a file name that does not exist. Any non-ASCII file name in a target repo can trigger it.

## Next step
Revisit when the Phase 3 rebase executor lands, or when a `Conflict` file name starts with a double quote. Fix: parse `_unmerged` the same way as `_staged` (`-z`, split on NUL) and add a test with a non-ASCII file name.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
