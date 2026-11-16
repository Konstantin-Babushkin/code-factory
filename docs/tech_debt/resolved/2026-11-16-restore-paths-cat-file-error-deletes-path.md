# Base-owned restore deletes a path when its Git existence check fails

Severity: blocker
Effort: low
Status: resolved
Resolved in: commit "fix(git): refuse base-owned restore when the base path lookup fails"
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/clients/git.py:417
- tests/test_git_client.py:1425

## Context
`GitClient._restore_one` treats every nonzero `git cat-file -e <ref>:<path>` result as proof that the base lacks the path. A simulated exit 128 with `fatal: object unavailable` made `restore_paths` remove a tracked `STATE.md` and commit the deletion instead of failing. Git also returns 128 for an actually absent path, so the exit code alone cannot distinguish the cases. Existing restore tests cover absent paths and failures in later Git steps, not this failure.

## Why it matters
An unavailable or corrupt base object can silently turn a publish-time restore into a deletion commit, then push that branch for review. This violates the base-owned-path guarantee in L39. The current enji-guard-radar store has no base-owned paths; the drained dogfood store configures `.planning/STATE.md`.

## Next step
Use a Git tree listing that distinguishes an absent path from a failed lookup, refuse any lookup error, and add a regression test that makes the lookup fail while a tracked path exists.
