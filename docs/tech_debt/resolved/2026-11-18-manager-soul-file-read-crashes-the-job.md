# A non-UTF-8 or unreadable soul.md crashes every manager run

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: commit "fix(manager): close decisions that cannot get a human outcome and type the soul read errors"
Date: 2026-11-18
Source: final whole-branch review of the manager agent (fix wave report)
Related files:
- src/code_factory/manager_store.py (`read_global_soul`, `read_project_soul`)
- src/code_factory/manager_run.py (`ManagerRunner._soul`)

## Context
Every other `ManagerStore` reader turns `UnicodeDecodeError` and `OSError` into a typed `StoreError`
(`read_manager_file`). The two soul readers do not: a hand-edited global or project `soul.md` with
non-UTF-8 bytes, or a permission problem, escapes `advance` as a raw traceback on every run.

## Why it matters
The soul is the one file the human edits by hand. The job stops deciding (correct: no soul means no
decisions) but fails with a traceback instead of a typed message naming the file. The watchdog's
30 minute hold still expires and alerts the human, so this is a diagnosability gap, not a silent one.

## Next step
Route both readers through `read_manager_file` and have `manager run` print the typed error with the
path, as it already does for `GlobalSoulMissingError`. Add tests for non-UTF-8 and unreadable files.
