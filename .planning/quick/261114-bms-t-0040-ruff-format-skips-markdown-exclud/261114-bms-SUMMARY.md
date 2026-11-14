---
phase: quick-261114-bms
plan: 01
subsystem: tooling
tags: [ruff, markdown, decision-log, tech-debt]
requires: []
provides:
  - "ruff format skips *.md"
  - "L40 decision"
affects: [make verify, pre-commit verify hook]
key-files:
  modified:
    - pyproject.toml
    - docs/architecture/decision_log.md
  renamed:
    - docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md
decisions:
  - "L40: ruff format skips markdown via [tool.ruff.format] exclude"
status: complete
completed: 2026-11-14
commits: 1
plan_head_before: 6e77d1d63c9cf3336154e52f67b27505c4dd00f5
plan_head_after: 1e988ef
actuals:
  tokens: 2500
  tasks: 3
  commits: 1
---

# Quick 261114-bms: ruff format skips markdown Summary

`[tool.ruff.format] exclude = ["*.md"]` added to pyproject.toml, so unformatted python fences in `.planning/`, `docs/` and `.code-factory/` markdown no longer fail `make verify`; `*.py` still formatted.

## Commit

- 1e988ef: `chore(ruff): skip markdown in ruff format` (pyproject.toml, decision_log.md L40, debt file moved to resolved/)

## Verification

- Spec check 1: markdown probes in three dirs, `ruff format --check .` rc=0 (was rc=1 at HEAD)
- Spec check 2: unformatted `tests/zz_fmt_probe.py` still reported (count 1)
- Spec check 3: `[tool.ruff.format]` followed by `exclude = ["*.md"]`
- Spec check 4: L40 heading count 1
- Spec check 5: resolved file present, active absent, Status/Resolved-in count 2
- Spec check 6: `make verify` -> `2644 passed, 6 deselected in 419.05s (0:06:59)`, rc=0; pre-commit hook re-ran on commit and passed

## Deviations from Plan

None. The commit trailer uses this session's own attribution (Claude Sonnet 5.5) per the orchestrator constraint, rather than the plan's example trailer.

## Debt / ideas

No new debt or idea item filed. Resolved: `docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md`.

## Known Stubs

None.

## Self-Check: PASSED
