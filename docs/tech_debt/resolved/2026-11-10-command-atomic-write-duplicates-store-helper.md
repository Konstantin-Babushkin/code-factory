# Command executor's atomic write duplicates the store helper without fsync

Severity: must
Effort: low
Status: resolved
Resolved in: T-0014 commit "refactor(fsutil): share the durable atomic write between store and command stage"
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md IN-03, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/stages/command.py:64-67 (`write_file_atomic`)
- src/code_factory/task_store.py (`write_text_atomic`)

## Context
`write_file_atomic` in `command.py` copies `task_store.write_text_atomic` but has no `fsync` and uses a fixed temp name. `stages` may not import `task_store` (import-linter contract), so the shared helper belongs in a leaf module such as `code_factory/fsutil.py`. The marker, pid and exit files are crash-recovery state.

## Why it matters
Two atomic-write implementations drift, and the weaker one guards the files a crash reconciliation relies on.

## Next step
Move the helper to a shared leaf module imported by both, with `fsync` and a unique temp name; add it to the import-linter contracts.
