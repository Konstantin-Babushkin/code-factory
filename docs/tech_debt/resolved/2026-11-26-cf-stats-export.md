# cf@2 has no stats or export command

Severity: nice
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: dropped by the operator for now; kept as idea docs/ideas/2026-11-26-cf-stats-export.md
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/stats.py (`stage_stats`, `stats_report`), src/code_factory/scoring.py (`RunScore`, `TaskOutcome`)
- src/code_factory/cli.py:493 (`handle_stats`), cli.py:499 (`handle_export`)
- src/code_factory/operations.py:606 (`stats`), operations.py:628 (`export`)

## Context
v1 had `code-factory stats` (per-stage pass rates, rework, cost from the task journals) and `code-factory export <task>` (a task's files as one archive). cf@2 shows runs with `cf ls` / `cf show` and the T3 UI; no aggregate view.

## Why it matters
No numbers on how often stages fail or how much rework a task needs, which the model-comparison and run-scoring ideas depend on.

## Next step
Revisit with idea 2026-11-10-llm-judge-run-scoring or 2026-11-10-replay-benchmark-model-comparison. Smallest port: `cf stats` over `t3 workflow list --json` results.
