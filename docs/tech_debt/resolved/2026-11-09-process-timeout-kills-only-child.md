# Process timeout kills only the direct child

Severity: must
Effort: low
Status: resolved
Date: 2026-11-09
Resolved in: T-0013 commit "fix(process): kill the whole process group on timeout; type stale git locks"
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-02), filed by plan 02-08
Related files:
- src/code_factory/process.py:54 (`run`, `subprocess.run` timeout)

## Context
On timeout `subprocess.run` kills only the direct child. Helpers such as `git-remote-https` or ssh survive. A killed `git rebase` or `commit` can also leave a stale `index.lock`, so the replay fails with a confusing error.

## Why it matters
That runs against the replay-safety invariant: re-running `tick` after a crash must not fail on a leftover from the previous attempt.

## Next step
Revisit when Phase 3 executors run git push or rebase from `tick`, or at the first stale `index.lock` or orphaned git helper. Fix: `start_new_session=True` plus `os.killpg` on timeout, and a typed stale-lock error from the git client.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
