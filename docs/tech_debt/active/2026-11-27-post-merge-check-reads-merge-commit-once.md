# The post-merge live check reads the PR's merge commit and fetches the base once

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0178 (L61 task 4, post-merge live check)
Related files:
- t3/workflows/lib/pipeline.ts (`pm-base` step in `postMergeCheck`)
- t3/workflows/lib/repo-ops.ts (`prepareBase`)

## Context
`pm-base` asks GitHub for the PR's `mergeCommit` once, fetches the base once and requires the merge commit to be an ancestor of the
tip. If GitHub sets `mergeCommit` a moment after the merge call returns, or the fetch does not yet see the merge, the check ends
`cannot-judge`: the repo is held and the operator unholds by hand. Nobody has seen this on a real repo (ASSUMPTION in
docs/guides/t3-workflows.md).

## Why it matters
A false `cannot-judge` stops the repo for a person to unhold, on a merge that was fine. It is safe (never a pass, no revert PR), only noisy.

## Next step
Revisit when the operator's live test on `spike`, or a real run, shows a `cannot-judge` whose merge commit was on the base a minute later:
retry the read and the fetch a few times with a short wait inside the step (as `findRevertPr` does).
