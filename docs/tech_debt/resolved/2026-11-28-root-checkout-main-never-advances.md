# The root checkout's `main` never advances, so `make` from the root runs an old Makefile

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: feat(factory): update timer fast-forwards the root checkout main (T-0220)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T23:29Z (after T-0216)
Related files:
- Makefile:122
- AGENTS.md
- .ai_skills/watcher/SKILL.md

## Context
cf merges every PR on GitHub; nothing fast-forwards `/factory/repos/code-factory`'s local `main`. Checked by hand at
23:30Z: local `main` is `532c669`, 12 commits behind `origin/main` (`d2ad548`). T-0216 (PR #180) made
`worktree.new` fetch and branch off `origin/main`, but `make worktree.new` run from the root still used the old
target (it printed "(base main)" and created the worktree at `532c669`). The same holds for every other target,
`AGENTS.md` and `.ai_skills/` read from the root.

## Why it matters
Fixes to the command surface and to the agent instructions do not reach anyone who works from the root checkout, the
place AGENTS.md and the watcher skill start from; agents read stale rules without noticing.

## Next step
Decide who keeps the root current (a post-merge `git pull --ff-only` when the root is clean, a check in `worktree.new`
that refuses a root behind origin, or the skill reading origin's files), then implement it. Needs a decision: it writes
to a shared checkout.
