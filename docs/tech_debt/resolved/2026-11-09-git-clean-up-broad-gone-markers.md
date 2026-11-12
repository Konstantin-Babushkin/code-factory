# `clean_up` treats broad errors as already gone

Severity: must
Effort: low
Status: resolved
Resolved in: T-0006 commit "fix(git): refuse clean_up while the worktree path remains"
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md WR-04), filed by plan 02-08
Related files:
- src/code_factory/clients/git.py:28 (`WORKTREE_GONE_MARKERS`)
- src/code_factory/clients/git.py:141 (`clean_up`)

## Context
`WORKTREE_GONE_MARKERS` matches any `No such file or directory`, which includes a wrong checkout path, and treats `is not a working tree` as success while an unregistered directory stays on disk. `clean_up` still logs `task git state removed`.

## Why it matters
This is silent partial success, which the INDEX defines as a blocker. It was downgraded from blocker to must on operator instruction (2026-11-09), solely because `clean_up` has no runtime caller until the merged-PR cleanup lands in Phase 3 or 4.

## Next step
Revisit when `clean_up` is about to get its first runtime caller. Hard trigger: this must be fixed before that caller lands. Fix: match git's exact wording, assert the worktree path is gone after the steps, and never log removed while it remains.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
