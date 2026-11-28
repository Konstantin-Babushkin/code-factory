# `make worktree.new` branches off the root checkout's local `main`, which lags origin

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(make): worktree.new branches off fetched origin/main (T-0216)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T21:08Z
Related files:
- Makefile:122
- .ai_skills/watcher/SKILL.md

## Context
`worktree.new` uses `BASE=$(git symbolic-ref --short HEAD)` (`Makefile:125`), the root checkout's current branch.
cf merges on GitHub, so nothing advances the root's local `main`. Checked by hand at 21:10Z: the new worktree came up
at `532c669` while `origin/main` was `e69dc2d` (8 merged PRs ahead). The watcher skill (section 2.2) tells the watcher
to file debt from a `make worktree.new` worktree after reading code, so its review and its docs PR start from old code.

## Why it matters
Debt filed against a stale tree can cite code that is already fixed or moved, and its PR can conflict; nothing warns.

## Next step
Have `worktree.new` fetch and base on `origin/main` (or take `BASE=`, defaulting to `origin/main`), keeping
`worktree.base` for `worktree.land`; say so in the target's help line.
