# Stale gsd-core installs on the operator machine

Severity: must
Effort: high
Status: resolved
Resolved in: no code change; checked 2026-11-12: ~/.claude/gsd-core/VERSION is 1.20.10, ~/.agents/skills holds no gsd-* copies, and infra/factory/Dockerfile pins GSD_VERSION
Date: 2026-11-06
Source: headless gsd spike (claude -p / codex exec), see docs/design/v0.md §Spike findings
Related files:
- ~/.claude/gsd-core/VERSION (1.10.0)
- ~/.agents/skills/gsd-* (23 skills, older version)

## Context
The Claude Code global gsd-core install is 1.10.0; upstream `open-gsd/gsd-core`
is 1.20.1 (2026-11-05). `~/.agents/skills` holds 23 older gsd skills that shadow
a project-local Codex install (installer warns "23 triggers shadowed").

## Why it matters
code-factory invokes gsd stages headless and relies on documented JSON verbs
(`planning.inspect`, `verification status`) and config keys that may not exist
or behave differently in 1.10.0. Mixed versions across CLIs make verifier and
implementer runs non-comparable.

## Next step
Upgrade the global Claude install to the pinned version
(`pnpm dlx @opengsd/gsd-core@<pin> --claude --global`), remove or upgrade the
`~/.agents/skills/gsd-*` copies, and record the pinned gsd version in the
code-factory config before the first real conveyor run.
