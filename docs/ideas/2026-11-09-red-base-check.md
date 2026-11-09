# Red-base check before implement

Date: 2026-11-09
Source: Phase 3 discussion, D-15 (requirement TICK-09)
Related files:
- docs/architecture/decision_log.md L24
- docs/design/v0.md §11
- src/code_factory/default_pipeline.yaml

## Context
Run `verify_command` on the base once per base sha before the `implement` stage.
A red base would end the task `blocked` with "base is red" instead of spending
agent runs on it. The pipeline cannot express "a failed command stage ends in
`blocked`": a failed command is `fail`, routed by `on_fail`.

## Why it matters
No agent spend on a red base. Without the check a red base makes `verify_cmd`
fail every attempt; the verify -> implement loop is bounded by
`max_attempts_per_stage`, so the task ends `failed` with the red output in
`last_error` after a few wasted implement runs.

## Next step
Needs a way for a pipeline stage to end in `blocked`. Revisit when a red base
costs a real run.
