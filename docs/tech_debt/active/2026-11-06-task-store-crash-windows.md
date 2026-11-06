# Task store crash windows: journal line and reject notes

Severity: nice
Status: active
Date: 2026-11-06
Source: plan 01-03 (task store hardening), decision D-08
Related files:
- src/code_factory/task_store.py (save_transition, create_task, append_brief_notes)

## Context
Two known windows where a crash leaves the store slightly inconsistent. Neither
corrupts `task.yaml`, which stays the source of truth.

1. Journal line (D-08): `task.yaml` is renamed into place before its
   `journal.jsonl` line is appended. A crash between the two loses at most one
   journal line; task state is never lost.
2. Reject notes: `reject` appends the notes to `brief.md` before the state write
   (`save_transition`). A crash in between, then a re-run of the same reject,
   appends the notes twice.

## Why it matters
Anything that reads `journal.jsonl` as a complete history (alert dedup,
reconcile, cost accounting) can miss one transition. Duplicated notes in
`brief.md` are noise the next agent reads. No state is lost in either case.

## Next step
Revisit when any decision (alert dedup, reconcile) reads `journal.jsonl`, or when
duplicated notes are seen. Fix options: reconcile the journal tail against
`task.yaml` on load; mark appended notes with the transition timestamp and skip
a heading that is already present.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
