# `runtimeProblemText` (policy.ts) and `diskRecord` (watch.ts) have no table test

Severity: nice
Effort: low
Status: resolved
Resolved in: test(t3): table-test runtimeProblemText and diskRecord
Date: 2026-11-28
Source: night debt audit 3 (exported names of policy.ts and watch.ts not named in any t3/tests file)
Related files:
- t3/workflows/lib/policy.ts:685
- t3/workflows/lib/pipeline.ts:519
- t3/workflows/lib/watch.ts:156
- t3/workflows/cf-watch.ts:205

## Context
AGENTS.md requires every pipeline decision in `lib/policy.ts` to be a pure function with table
tests. `runtimeProblemText` (policy.ts:685) picks between the `unavailable` and the
`failed`/`refused` text of a runtime port result and feeds five pipeline say lines and the
`detail` of the runtime-check result (pipeline.ts:519-577); no file in t3/tests names it.
`diskRecord` (watch.ts:156) is the low/ok decision cf-watch stores in its ledger (cf-watch.ts:205);
only its caller `diskTransition` is tested, and the `freeGb === minGb` edge is pinned by no case.

## Why it matters
A changed branch (wrong field, inverted comparison) passes the unit suite and only shows as a wrong
alert or say line on a live run.

## Next step
Add table cases: `runtimeProblemText` for `unavailable` (text names what is missing), `failed` and
`refused` (the reason as is) in policy.test.ts; `diskRecord` below, equal to and above the minimum
in watch.test.ts.
