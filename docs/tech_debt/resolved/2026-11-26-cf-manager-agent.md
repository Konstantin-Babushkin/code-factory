# cf@2 has no manager agent at gates (L49)

Severity: nice
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: dropped by the operator for now; kept as idea docs/ideas/done/2026-11-26-cf-manager-agent.md
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/manager.py, manager_run.py, manager_store.py, manager_desk.py
- src/code_factory/prompts/ (manager prompt and soul files)
- docs/superpowers/specs/2026-11-18-manager-agent-design.md

## Context
v1's manager agent answered human gates for YOLO projects with a verdict, a decision record and a soul file per project. cf@2 asks every gate question to the human (or auto-gates the spec on ambiguity).

## Why it matters
Without it no project runs unattended past a gate; the operator answers every question. It only matters together with YOLO merge (see 2026-11-26-cf-yolo-merge).

## Next step
Revisit when a project should run without a human at the gates. Design it on T3 primitives (an agent step answering `ask`) and log a decision before porting.
