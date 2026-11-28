# README, pyproject, Makefile, infra and several docs still call cf@2 the current pipeline

Severity: nice
Effort: low
Status: resolved
Resolved in: 6df213d5d58439fa71b9bfbb8d1807881362594c
Date: 2026-11-27
Source: T-0186 (the cf@2 wording fix in AGENTS.md, overview.md and design/t3-workflows.md)
Related files:
- README.md:8
- README.md:18
- pyproject.toml:4
- Makefile:86
- Makefile:114
- infra/factory/update.sh:2
- infra/factory/entrypoint.sh:32
- infra/factory/Dockerfile:84
- docs/design/v0.md:4
- docs/HOW_TO_DEVELOP.md:42
- docs/guides/dogfood.md:4

## Context
cf.ts registers cf@6, cf@7 and cf@8; cf@2 is long removed. These files still call cf@2 the deployed or current
pipeline. The decision-log and history mentions of cf@2 are on purpose and not part of this item.

## Why it matters
Operators and agents read README, Makefile help and HOW_TO_DEVELOP as current. A removed version name misleads them
and goes stale on each bump.

## Next step
Replace each with version-free wording ("the cf workflow", live versions in `t3/workflows/cf.ts`), as T-0186 did.
