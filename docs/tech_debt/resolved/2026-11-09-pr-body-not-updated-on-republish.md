# PR body is not updated when a changes-requested round re-publishes

Severity: must
Effort: high
Status: resolved
Resolved in: T-0054 commit "fix(publish): update the pr body when a pr is reused"
Date: 2026-11-09
Source: plan 03-06 (publish_pr executor, D-11 / D-12)
Related files:
- src/code_factory/stages/publish_pr.py (`_reuse_or_create`)
- src/code_factory/ports.py (`CodeHost`)

## Context
After a changes-requested round the task re-runs `publish_pr`. The executor pushes the new commits with `--force-with-lease` and reuses the open pull request, but the PR body keeps the first run's proof. `CodeHost` has no body update (D-11 adds no `CodeHost` method), so the reused PR is never edited. The current body is rendered into `review.md` in the task dir on every run.

## Why it matters
A reviewer reading the PR sees stale verify output and a stale summary of what was done, while the branch holds newer commits. The proof in the body no longer matches the code.

## Next step
Revisit when the first changes-requested round shows a stale body. Fix: add `CodeHost.update_pr_body(pr_url, body)` backed by `gh pr edit --body-file=-` (opted out in the Phase 2 coverage rows as "not needed yet"), call it from `_reuse_or_create` when a PR is reused, and add a contract case for fake and gh-stub.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
