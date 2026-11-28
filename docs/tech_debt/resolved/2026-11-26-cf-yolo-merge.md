# cf@2 never merges a PR by itself (YOLO mode, L47)

Severity: nice
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: PR "T-0108: cf@3: YOLO mode (auto gates, merge on green, live test, revert + hold)"
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/yolo.py (`decide_merge`: merge when checks pass, wait, or fail)
- src/code_factory/tick.py (YOLO PR gate), src/code_factory/models.py (`yolo` config)
- t3/workflows/cf.ts (merge is always a human answer: merge / changes / close)

## Context
v1 YOLO projects had no human gates: the runner merged a PR once its checks passed. cf@2 always waits for the human merge answer.

## Why it matters
A project that wants unattended merges cannot get them. Low cost while one operator reviews every PR.

## Next step
Revisit with the manager agent (docs/ideas/done/2026-11-26-cf-manager-agent.md). A pure `decideMerge(checks, waited)` in `lib/policy.ts` with table tests is the smallest port.
