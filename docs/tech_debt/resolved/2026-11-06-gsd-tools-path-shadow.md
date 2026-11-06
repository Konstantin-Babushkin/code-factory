# `gsd-tools` on PATH is gsd-sdk, shadows the gsd-core shim

Severity: blocker
Status: resolved
Resolved in: host action 2026-11-06, `pnpm remove -g @opengsd/get-shit-done-redux` (operator approved); `command -v gsd-tools` now finds nothing, shims fall back to ~/.claude/gsd-core
Date: 2026-11-06
Source: M1 planning session (gsd-ingest-docs bootstrap)
Related files:
- /home/kb/.local/share/pnpm/bin/gsd-tools (gsd-sdk v1.1.0)
- ~/.claude/gsd-core/bin/gsd-tools.cjs (gsd-core 1.10.0, the intended tool)
- ~/.claude/gsd-core/workflows/*.md (shim resolution order)

## Context
gsd workflow shims resolve `gsd-tools` in this order: repo-local
`gsd-core/bin`, `.claude/gsd-core/bin`, `.codex/...`, then `command -v
gsd-tools`, and only then `~/.claude/gsd-core/bin/gsd-tools.cjs`. On the
operator machine `command -v gsd-tools` finds the pnpm-global gsd-sdk. Its
`init <text>` is not the gsd-core `init <workflow>` query: it starts an
autonomous new-project run (headless Sonnet sessions, 4 researchers, git
commits). Running `gsd-tools init ingest-docs` launched one: ~$0.24 spent,
two commits with a wrong PROJECT.md (reverted by `git reset` to d91ea1e).

## Why it matters
Any gsd workflow step that calls `gsd_run init ...` on this machine can start
paid, unattended LLM sessions and commit to the current branch. Paid-API drain
and unreviewed commits.

## Next step
Operator picks one: remove the global gsd-sdk (`pnpm remove -g` its package),
or install gsd-core project-local (`.claude/gsd-core/`, wins the shim order).
Until then, agents call `node ~/.claude/gsd-core/bin/gsd-tools.cjs` explicitly.
Pair with `2026-11-06-stale-gsd-installs`.
