# GitClient `_ref` blocks only a leading dash

Severity: must
Effort: low
Status: resolved
Resolved in: fix(git): refuse non-factory branches in push and clean_up
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md WR-01), filed by plan 02-08
Related files:
- src/code_factory/clients/git.py:226 (`_ref`)
- src/code_factory/clients/git.py:130 (`push`)
- src/code_factory/clients/git.py:141 (`clean_up`)

## Context
`_ref` rejects only an empty value or a leading dash. A branch such as `HEAD:refs/heads/main` or `a:b` passes, so `push` force-pushes another ref, and `clean_up` will delete any local and remote branch, including `main` or the base ref. The risk is latent while branches are always `cf/<slug>`.

## Why it matters
The damage is irreversible on the remote, and the method is named as the guard but does not guard. A bug in a Phase 3 caller turns into a deleted default branch.

## Next step
Revisit when the first Phase 3 executor calls `push` or `clean_up`. Fix: a strict branch pattern (no `:`, `..`, whitespace or trailing `/`), push `refs/heads/<b>:refs/heads/<b>`, and make `clean_up` refuse names without the `cf/` prefix.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
