# cf@2 has no per-project stage list (v1 `lifecycle:` override)

Severity: nice
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: dropped by the operator for now; kept as idea docs/ideas/2026-11-26-cf-custom-stage-list.md
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/default_pipeline.yaml (the default stage list)
- src/code_factory/models.py:426 (`lifecycle` override in the project config), src/code_factory/pipeline.py:66
- src/code_factory/pipeline_rules.py (stage list checks, L18)

## Context
v1 read its pipeline from yaml, and a project config could replace the stage list. cf@2 has one fixed pipeline in `cf.ts` with per-repo switches (gates, e2e, acceptance).

## Why it matters
A project that needs another stage order or an extra command stage needs a change to `cf.ts` for every repo.

## Next step
Revisit when a repo needs a stage cf@2 lacks. Prefer a new per-repo switch over a general stage language.
