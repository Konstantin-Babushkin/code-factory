# `make verify` in a fresh worktree runs a full Stryker pass and does not finish in 10 minutes

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Date: 2026-11-28
Resolved in: 4392f40 feat(t3): share the Stryker incremental file across worktrees (T-0217)
Source: cf watcher passes 2026-11-28 (PRs #164, #171, #175)
Related files:
- Makefile:13
- Makefile:169
- .gitignore:29

## Context
`verify` ends with `t3.mutation-incremental` (`stryker run`). Its incremental file `t3/reports/stryker-incremental.json`
is git-ignored (`.gitignore:29` ignores `t3/reports/`), so a fresh worktree has none and Stryker logs "No incremental
result file found ..., a full mutation testing run will be performed" (~6,700 mutants). Three watcher runs of
`make verify` today were cut by a 10-minute timeout at this step, every earlier step green.

## Why it matters
The one gate (AGENTS.md) cannot be finished in the place the repo says to work (`make worktree.new`), so its result
gets reported as "green except mutation" and the gate erodes.

## Next step
Copying the root checkout's incremental file into the worktree is not enough: tried at 21:11Z, Stryker still had 3,686
mutants to re-test (the root file is from an old run) and was cut again. Keep a fresh incremental file where every
worktree finds it (for example refreshed by the post-merge step and copied in by `worktree.new`), or give
`t3.mutation-incremental` a diff-scoped mode against the base; measure that `make verify` finishes in a new worktree.
