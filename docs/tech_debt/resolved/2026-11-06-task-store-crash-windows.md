# Task store crash windows: journal line and reject notes

Severity: nice
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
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

## Note 2026-11-09 (plan 03-09)
Reconcile reads leases from `task.yaml`, never from the journal, so the lost-journal-line window (1) stays cosmetic for the tick: the run lease and its facts are saved with `save_task` (no journal line by design) and every replayed side file (artifact, feedback, questions) is an idempotent rewrite that precedes `save_transition`. The `answer` notes added in plan 03-10 share the reject-notes window (2). The trigger "reconcile reads the journal" did not fire.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
