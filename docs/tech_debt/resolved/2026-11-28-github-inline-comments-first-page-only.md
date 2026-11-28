# The GitHub port reads only the first 100 inline review comments of a PR

Severity: must
Effort: low
Status: resolved
Resolved in: T-0196 commit "fix(t3): github port reads every page of inline review comments"
Date: 2026-11-28
Source: night debt audit 3 (read of lib/ports/github.ts)
Related files:
- t3/workflows/lib/ports/github.ts:134
- t3/workflows/lib/ports/github.ts:249
- t3/workflows/lib/ports/github.ts:260
- t3/tests/github-real.test.ts:49

## Context
`readInline` calls `gh api repos/<o>/<r>/pulls/<n>/comments?per_page=100` without `--paginate`
(github.ts:249, `INLINE_PER_PAGE = 100` at :134). The REST endpoint lists review comments in ascending id order (oldest
first), so on a PR with more than 100 inline comments every later page is dropped without a word.
`readPr` then filters by `since` (:260), which keeps only comments newer than the last round: exactly
the ones on the pages that were never read. github-real.test.ts:49 pins the single-page URL.

## Why it matters
A long review that goes through several changes-requested rounds can lose the newest inline comments
from the rework brief, so the agent works on the old feedback and the PR comes back unchanged.
A silent partial read, against the no-silent-fallback rule in CODING_VALUES.md.

## Next step
Add `--paginate` to the `gh api` call (gh joins the JSON arrays of all pages; check the joined
output against the gh 2.106.0 behaviour before relying on it), keep `parseInline` as is, update the
github-real test, and add a fake-gh case with two pages where the comment after `since` is on page 2.

Note: `--paginate` alone does not join pages (gh 2.106.0: each page is a separate JSON array); the fix uses `--paginate --slurp` and flattens the pages.
