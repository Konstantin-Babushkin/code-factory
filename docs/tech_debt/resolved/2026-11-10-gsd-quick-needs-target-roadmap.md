# The implement stage skips /gsd-quick when the target has no ROADMAP.md

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-16, operator: a target without .planning/ROADMAP.md is rare and the skip shows in the agent summary; no non-Claude implementer is planned
Date: 2026-11-10
Source: SC7 smoke run 2026-11-10 (03-UAT.md test 4); the implementer's own ai_review summary
Related files:
- src/code_factory/prompts/implement.md:23 (`/gsd-quick --validate`)
- .planning/REQUIREMENTS.md STAGE-02 (names the same command)
- tests/test_smoke_tick.py (target repo has README.md only, no `.planning/ROADMAP.md`)

## Context
In the smoke the implementer reported it did not run `/gsd-quick --validate`: gsd's init returned `roadmap_exists=false` and the quick workflow stops without a ROADMAP.md, and `commit_docs=true` would commit `.planning/` files that the spec forbids. It implemented by hand and still passed `run_checks` and `ai_review`. This is the agent's own account; nothing in the runner checks that the command ran.

## Why it matters
STAGE-02 and the implement prompt promise gsd's quick workflow with `--validate`. On any target without a ROADMAP.md the stage silently runs as plain hand-coding, and the pipeline treats it as success. The `ai_review` model is then the only check that the validate step was skipped.

## Next step
Operator decision: (a) seed a minimal `.planning/ROADMAP.md` in the task worktree and exclude it through `info/exclude`, (b) change the prompt and STAGE-02 to say the validate step is optional when gsd refuses, or (c) require targets to carry a ROADMAP.md. 

Seen again 2026-11-10: with the smoke repo seeded (minimal `.planning/` with a one-phase ROADMAP.md, `commit_docs: false`), `/gsd-quick` ran in smoke run 2 and committed only the task's own file. The open decision is for real targets without a ROADMAP.md.

## Merged in: the prompt is Claude-only (from `2026-11-10-implement-prompt-claude-only`)
`/gsd-quick --validate` is a slash command only a Claude agent can run, and STAGE-02
names it. L25 reads token usage per provider, but a `t3:` block with another
provider would still be told to run it, fail the implement stage and spend every
attempt. Trigger: the first non-Claude implementer. Fix: a provider-neutral
instruction or one prompt per provider, and amend STAGE-02. Decide it together
with the options above.
