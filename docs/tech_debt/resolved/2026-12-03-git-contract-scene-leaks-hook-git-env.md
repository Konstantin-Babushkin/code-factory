# Git contract tests fail under the pre-commit hook: the hook's GIT_* env leaks into their repos

Severity: must
Effort: low
Status: resolved
Resolved in: the commit that moved this file (`git log -- <this file>`); cause confirmed: with GIT_DIR and GIT_INDEX_FILE set as a hook sets them, 24 of 26 t3/tests/git-real.test.ts tests failed before the fix and all pass after
Date: 2026-12-03
Source: committing the factory.build skill-archive fix (conversation, 2026-12-03)
Related files:
- t3/tests/contract/git-real-scene.ts:40

## Context
`make verify` passes when run by hand but fails as the pre-commit hook: `t3.test` runs the real git contract scene, and every case fails with `fatal: a branch named 'main' already exists` (status 128 from `createRemote`). The scene's `git()` helper passes `{ ...process.env }` to `execFileSync`, so the `GIT_*` variables git sets for a hook (`GIT_DIR`, `GIT_INDEX_FILE`, ...) reach the throwaway repos and point them at the real repo. Cause confirmed by running the tests with those variables set.

## Why it matters
No commit can pass the hook, so the gate is bypassed with `--no-verify` and stops meaning anything.

## Next step
Done: `useIsolatedGitEnv` drops inherited `GIT_*` variables for the duration of the scene.
