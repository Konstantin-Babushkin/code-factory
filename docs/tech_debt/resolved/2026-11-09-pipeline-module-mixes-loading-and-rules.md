# pipeline.py mixes pipeline loading with the L18 rule checks

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0029 commit "refactor(pipeline): move the L18 rule checks into pipeline_rules"
Date: 2026-11-09
Source: plan 01-03, which kept the rules in pipeline.py as the plan specified
Related files:
- src/code_factory/pipeline.py

## Context
`pipeline.py` loads the default and override pipelines, resolves prompts and pins
copies (I/O and parsing), and now also holds about 200 lines of pure rule
functions behind `check_pipeline`. Two reasons to change in one file.

## Why it matters
Rules will grow with every new stage kind or field type. Loading and rules change
for different reasons, and the pure rules are the part with table tests.

## Next step
Revisit when the next rule or stage kind is added: move the rule functions and
`RESERVED_NAMES` / `BUILTIN_PLACEHOLDERS` into `pipeline_rules.py`
(imports `models` and `reports` only) and keep `check_pipeline` re-exported.
