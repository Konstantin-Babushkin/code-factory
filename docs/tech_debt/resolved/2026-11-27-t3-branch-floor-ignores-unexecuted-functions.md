# The lib/ branch-coverage floor does not fall when whole functions lose their tests

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0165 commit "test(t3): floor lib line and function coverage"
Date: 2026-11-27
Source: T-0139 (cf-ports task 0, L59), found while demonstrating a failing check
Related files:
- Makefile (t3.test)

## Context
`make t3.test` fails below 93% branch coverage of `t3/workflows/lib` (`--test-coverage-branches`). V8 reports branches only inside functions that ran, so replacing `policy.test.ts` with one trivial test left branch coverage at 94.44% (line coverage fell from 98.33% to 72.72%, functions from 97.99% to 37.29%) and the floor passed. Only the Stryker break threshold failed (score 22.09).

## Why it matters
Mutation testing is the real guard, but the coverage floor was meant as a cheap second one and does not catch deleted tests of whole functions.

## Next step
Add `--test-coverage-lines` and `--test-coverage-functions` floors at today's values (98 and 97) to `t3.test`, or drop the floor in favour of the mutation score once the operator decides.
