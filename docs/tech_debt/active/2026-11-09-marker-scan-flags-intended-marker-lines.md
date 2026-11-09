# continue_rebase flags intended conflict-marker lines in staged files

Severity: nice
Status: active
Date: 2026-11-09
Source: plan 02-08 Part A, the WR-03 fix (new finding, not in 02-REVIEW.md)
Related files:
- src/code_factory/clients/git.py:87 (`continue_rebase`)
- src/code_factory/clients/git.py:197 (`_staged`)

## Context
The full-file scan of every unmerged and staged non-deleted file returns `Conflict` on every continue for a replayed commit that touches a file whose real content has lines starting with `<<<<<<<` or `>>>>>>>`. It fails closed (no bad commit), but the rebase stage would exhaust its attempts and block. No such line exists in this repo today: `git grep -nE '^(<<<<<<<|>>>>>>>)'` prints nothing.

## Why it matters
A target repo with such files (docs about merge conflicts, test fixtures) could never finish a rebase through this client.

## Next step
Revisit when the first `Conflict` whose file holds intended marker lines, or when a target repo is known to have such files. Fix: check only the lines the in-progress commit adds relative to HEAD (`git diff --cached -U0`), honoring `conflict-marker-size`.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
