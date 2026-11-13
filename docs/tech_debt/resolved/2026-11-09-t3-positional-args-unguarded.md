# T3 positional arguments are not guarded against a leading dash

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-12, latent only; ids come from t3 output and checkouts are absolute. Reopen if an id or path ever comes from operator or agent input
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-04), filed by plan 02-08
Related files:
- src/code_factory/clients/t3.py:136 (`ensure_project`)
- src/code_factory/clients/t3.py:164 (`start_thread`)
- src/code_factory/clients/t3.py:198 (`send`)
- src/code_factory/clients/t3.py:216 (`show`)

## Context
`thread_id` and `str(checkout)` are passed positionally, so a value starting with `-` would be parsed as an option. `GitClient._ref` guards this and the T3 client does not. Today ids come from t3's own output and checkouts are absolute.

## Why it matters
Only reachable when an id or path comes from outside the client, so the exposure is latent.

## Next step
Revisit when a thread id or checkout path comes from operator or agent input. Fix: validate `thread_id` (word characters, `:`, `.`, `-`, no leading dash), reject relative checkouts, and use `--` where t3 accepts it.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
