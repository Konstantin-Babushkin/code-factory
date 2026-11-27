# Lint and check errors tell the agent how to fix them

Date: 2026-11-27
Source: Fowler "Harness engineering" (custom linter messages for agents)
Related files:
- t3/eslint.config.js
- t3/.dependency-cruiser.cjs
- pyproject.toml (import-linter contracts)
- Makefile (`verify`)

## Context
Our sensors (ESLint, dependency-cruiser, import-linter, mypy, the fake-done scan) report what broke,
not what to do. The article writes custom rule messages that carry the fix, so the agent corrects
itself in the same round.

## Why it matters
Fewer implement/fix rounds per task, and fewer agent workarounds such as an ignore comment or a
moved import that dodges a port boundary (L59). Cheap: messages only, no new tool.

## Next step
When a task log shows a repeat fix round on the same rule, add a fix hint to that rule's message
(dependency-cruiser `comment`, import-linter contract name, ESLint `no-restricted-*` message).
