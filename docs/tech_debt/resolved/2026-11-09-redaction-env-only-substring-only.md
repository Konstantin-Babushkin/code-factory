# Redaction knows only env secrets and exact substrings

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-03), filed by plan 02-08
Related files:
- src/code_factory/process.py:95 (`redact`)
- src/code_factory/process.py:101 (`secret_values`)

## Context
`secret_values` reads the environment only, while in the container the gh token lives in gh's config file. Very short values would redact common characters everywhere, and encoded variants are not matched, which is exactly what CR-01 hit: `InvalidURL` repr-escapes a token with a newline. Plan 02-08 worked around it by making Telegram name only the exception class.

Seen again 2026-11-10: 03-REVIEW IN-02: names such as `*_PAT`, `*_AUTH`, `*_CREDENTIALS` and URLs with embedded passwords are never redacted, and a short value such as `1` is replaced throughout prompts, PR bodies and git output.

## Why it matters
SEC-01 rests on the assumption that output never echoes a secret in a form substring redaction misses. Phase 3 puts gh and git output into task files, which widens the exposure.

## Next step
Revisit when Phase 3 starts, or when any env secret is shorter than 8 characters. Fix options: skip secrets shorter than 8 characters, also redact the repr-escaped and URL-quoted forms, read the gh token at startup, or record the reliance in the decision log.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
