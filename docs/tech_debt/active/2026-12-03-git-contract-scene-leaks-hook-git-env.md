# Git contract tests fail under the pre-commit hook: the hook's GIT_* env leaks into their repos

Severity: must
Effort: low
Status: active
Date: 2026-12-03
Source: committing the factory.build skill-archive fix (conversation, 2026-12-03)
Related files:
- t3/tests/contract/git-real-scene.ts:40

## Context
`make verify` passes when run by hand but fails as the pre-commit hook: `t3.test` runs the real git contract scene, and every case fails with `fatal: a branch named 'main' already exists` (status 128 from `createRemote`). The scene's `git()` helper passes `{ ...process.env }` to `execFileSync`, so the `GIT_*` variables git sets for a hook (`GIT_DIR`, `GIT_INDEX_FILE`, ...) reach the throwaway repos and point them at the real repo. Cause inferred from the helper and the symptom; not confirmed by dropping the variables.

## Why it matters
No commit can pass the hook, so the gate is bypassed with `--no-verify` and stops meaning anything.

## Next step
Drop every `GIT_*` variable from the env `git()` passes in `git-real-scene.ts`, then commit once with the hook on to confirm.
