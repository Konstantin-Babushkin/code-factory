# prompts.test.ts reads cf.ts source and prompt files

Severity: must
Effort: low
Status: resolved
Resolved in: 2473175, T-0147 (cf-ports 3: loader.test.ts and prompts.test.ts deleted; the prompt placeholders, the acceptance and discuss prompt checks and the example config defaults are scenarios in pipeline.test.ts on the fake engine)
Date: 2026-11-27
Source: T-0139 (cf-ports task 0, L59)
Related files:
- t3/tests/prompts.test.ts:8

## Context
`t3/tests/prompts.test.ts` greps `t3/workflows/cf.ts` for the `fill(prompts.acceptance, ...)` call and matches prompt text. The new ESLint rule (cf-ports 4a.2) bans tests reading `t3/workflows/`; the four reads carry a scoped disable naming this item.

## Why it matters
A grep on source kills no mutant and passes while behaviour breaks (or fails on a harmless rewrite); the same smell task 3 removes from `loader.test.ts`.

## Next step
Revisit when task 3 (cf-ports) lands `lib/pipeline.ts`: assert through the pipeline on the fake engine that every `{{var}}` of each prompt is filled, then drop the disables.
