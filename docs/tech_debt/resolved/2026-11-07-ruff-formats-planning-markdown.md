# `make verify` fails on unformatted Python fences in planning markdown

Severity: must
Effort: high
Status: resolved
Resolved in: T-0040 commit "chore(ruff): skip markdown in ruff format"
Date: 2026-11-07
Source: Phase 1 planning commit (pre-commit hook rejected `.planning/phases/01-lifecycle-rewrite/01-PATTERNS.md`)
Related files:
- pyproject.toml ([tool.ruff] extend-exclude)
- Makefile (lint: `uv run ruff format --check .`)
- .pre-commit-config.yaml (verify hook runs on every commit)

## Context
`ruff format --check .` also formats Python code fences inside markdown files.
Any `.planning/` or `docs/` file with an unformatted Python excerpt (pattern maps,
SUMMARY files written by gsd executors) fails `make verify`, so the pre-commit hook
blocks every commit, including commits that touch no code, until someone reformats
the markdown.

## Why it matters
Planning and summary docs are written by agents mid-phase; a code-style gate on
prose excerpts turns into a commit blocker unrelated to the change. The workaround
(running `uv run ruff format <file>.md`) rewrites quoted excerpts.

## Next step
Operator choice: add `.planning` (and possibly `docs`) to `[tool.ruff] extend-exclude`
in pyproject.toml, or keep formatting fences and tell executors to run
`uv run ruff format` on markdown before committing. Revisit before the next phase's
planning or on the next blocked commit.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
