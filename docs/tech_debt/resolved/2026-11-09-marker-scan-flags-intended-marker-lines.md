# continue_rebase flags intended conflict-marker lines in staged files

Severity: must
Effort: low
Status: resolved
Resolved in: T-0010 commit "fix(git): ignore conflict-marker lines either side of the pick already has"
Date: 2026-11-09
Source: plan 02-08 Part A, the WR-03 fix (new finding, not in 02-REVIEW.md)
Related files:
- src/code_factory/clients/git.py:87 (`continue_rebase`)
- src/code_factory/clients/git.py:197 (`_staged`)

## Context
The full-file scan of every unmerged and staged non-deleted file returns `Conflict` on every continue for a replayed commit that touches a file whose real content has lines starting with `<<<<<<<` or `>>>>>>>`. It fails closed (no bad commit), but the rebase stage would exhaust its attempts and block. No such line exists in this repo today: `git grep -nE '^(<<<<<<<|>>>>>>>)'` prints nothing.

Seen again 2026-11-10: 03-REVIEW WR-11 (part 2): `continue_rebase` scans every staged path, not only unmerged ones; fix by also requiring a `=======` line and scanning only `--diff-filter=U` paths. Raised from nice to must: the rebase loop ends in NEEDS_HUMAN on any such file.

## Why it matters
A target repo with such files (docs about merge conflicts, test fixtures) could never finish a rebase through this client.

## Next step
Revisit when the first `Conflict` whose file holds intended marker lines, or when a target repo is known to have such files. Fix: check only the lines the in-progress commit adds relative to HEAD (`git diff --cached -U0`), honoring `conflict-marker-size`.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
