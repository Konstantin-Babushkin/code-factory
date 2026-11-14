# ProcessStartError blames the program when cwd is missing

Severity: nice
Effort: low
Status: resolved
Resolved in: commit "fix(process): name a missing working directory in ProcessStartError" (T-0032)
Date: 2026-11-09
Source: Phase 2 code review (.planning/phases/02-clients/02-REVIEW.md IN-01), filed by plan 02-08
Related files:
- src/code_factory/process.py:77 (`run`)
- src/code_factory/clients/github.py:164 (cwd = checkout)

## Context
A missing `cwd` makes `subprocess.run` raise `FileNotFoundError`, and the error reads cannot start gh: No such file or directory. That points at the binary instead of the checkout.

## Why it matters
A misleading message sends the operator looking for a missing `gh` when the checkout was removed.

## Next step
Revisit when the first misleading cannot-start report appears, or when Phase 3 runs gh against a removed checkout. Fix: check `cwd.is_dir()` first and raise a clear reason.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
