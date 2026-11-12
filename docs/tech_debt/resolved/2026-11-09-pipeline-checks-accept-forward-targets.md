# Pipeline loader accepts forward on_fail and meaningless on_reject

Severity: must
Effort: low
Status: resolved
Resolved in: commit "fix(pipeline): reject forward on_fail/on_reject and on_reject without a gate"
Date: 2026-11-09
Source: phase 1 code review WR-04 (`.planning/phases/01-lifecycle-rewrite/01-REVIEW.md`), confirmed by the phase verifier
Related files:
- src/code_factory/pipeline.py:200-202

## Context
`on_fail` and `on_reject` are checked only for existence. A forward target jumps to a stage whose `consumes` artifacts were never produced. `on_reject` on a stage with `gate: none` is accepted and silently ignored. A self-targeting `on_reject` also passes.

## Why it matters
A bad override pipeline passes `lifecycle check` and fails at run time, which L18 says must be a load error.

## Next step
Require the target index <= the current stage index, and reject `on_reject` when the stage gate is `none`. Add rows to the pipeline rule table in `tests/test_pipeline.py`. Do before Phase 3 consumes pipelines.
