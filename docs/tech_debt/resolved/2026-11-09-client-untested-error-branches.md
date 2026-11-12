# Two client error branches have no test

Severity: must
Effort: low
Status: resolved
Resolved in: commit "test(clients): cover git missing-binary and t3 find_thread bad-shape branches"
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md WR-07), filed by plan 02-08
Related files:
- src/code_factory/clients/git.py:212 (`_run`)
- src/code_factory/clients/t3.py:154 (`find_thread` bad-shape branch)

## Context
Plan 02-08 covered the Telegram OSError and connect-timeout branches and the git no-candidates continue path. Still uncovered: the git `_run` mapping of `ProcessError` (missing git binary or timeout) to `GitError`, and the t3 `find_thread` bad-shape branch.

## Why it matters
New behavior must ship with its tests; an untested error branch is where a regression hides unnoticed.

## Next step
Revisit when the next change touches git `_run` or `find_thread`. Fix: a `GitClient` with a bogus `argv_prefix`, and `Route("thread list *", stdout="{}")` for the bad shape.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
