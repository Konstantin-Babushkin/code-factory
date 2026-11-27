# lib/spend-cli.ts has no test (0% mutation score)

Severity: nice
Effort: low
Status: resolved
Resolved in: b61a767b894475e86da81a523d86755404c89b80 (the port commit the test builds on; the test itself is this commit, "test(t3): spend-cli.ts through its entry")
Date: 2026-11-27
Source: T-0139 (cf-ports task 0, L59)
Related files:
- t3/workflows/lib/spend-cli.ts

## Context
`t3/workflows/lib/spend-cli.ts` (14 lines) is not loaded by any test; Stryker reports all 11 of its mutants as no-coverage. The full-lib score is 82.74%, break threshold 80, so it counted against the margin. Since T-0145 the `*-cli.ts` entry files are excluded from Stryker's `mutate` (I/O glue), so the margin is no longer affected; the missing test remains.

## Why it matters
A bug there goes unseen until `cf spend` is run by hand.

## Next step
Add a test that runs the CLI entry on a temp transcript dir and asserts its output; or fold it into the transcripts port (task 9).
