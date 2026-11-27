# Spec depth chosen by expected pain of rework

Date: 2026-11-27
Source: Dex Horthy "12 rules for a software factory" (plan before build, expected pain)
Related files:
- t3/workflows/prompts/discuss.md
- t3/workflows/prompts/plan.md
- t3/workflows/lib/policy.ts

## Context
Every cf task goes through the same discuss/plan depth. The talk sizes planning by expected pain:
probability of rework times cost of rework. Schemas, contracts and public APIs get a strict spec;
small local changes get a short one.

## Why it matters
Saves tokens and time on trivial tasks, and focuses human alignment on the hard-to-change parts
(state shape, ports, migrations). The choice is a pipeline decision, so it belongs in `policy.ts`
as a pure function with table tests, fed by facts the spec already holds (kind, touched paths).

## Next step
Revisit when cost or time per run shows small tasks spending most of it in discuss/plan.
