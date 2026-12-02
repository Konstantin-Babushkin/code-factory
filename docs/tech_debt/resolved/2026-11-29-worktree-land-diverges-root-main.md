# `make worktree.land` commits on the root checkout's `main`, which blocks the root sync

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(make): remove worktree.land, land branches through PRs (T-0224)
Date: 2026-11-29
Source: T-0220 (L66, operator decision Q3)
Related files:
- Makefile:133
- infra/factory/sync_root.sh

## Context
`worktree.land` squash-merges `agent/<slug>` into the root checkout's current branch and commits there, locally. cf merges through
GitHub PRs, so a root that landed work this way has a local `main` with commits `origin/main` lacks. `sync_root.sh` (L66) fast-forwards the root
only when local `main` is an ancestor of `origin/main`; a diverged root logs `skip: diverged` on every pass and stays stale.

## Why it matters
One `worktree.land` on the root silently turns the root sync off, and the stale-Makefile problem T-0220 closed comes back with only a log line as signal.

## Next step
Decide whether `worktree.land` is still used. If not, remove it (and `worktree.new`'s `worktree.base` handling); if so, make it push a branch and open a PR instead of
committing on the root's `main`.
