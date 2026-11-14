# Debt feeder reads every untaken backlog item on each idle tick

Severity: nice
Effort: low
Status: wontfix
Closed: 2026-11-12, backlog is about 50 items against a 200-item trigger; reopen if the backlog reaches it
Date: 2026-11-10
Source: Phase 4 plan 04-03 (debt feeder)
Related files:
- src/code_factory/debt_feeder.py (`DebtFeeder.feed`, `_read`)
- src/code_factory/clients/git.py (`read_file_at_ref`)

## Context
An idle tick runs one `git show` per untaken backlog item, about 55 for code-factory today, every `tick.every_minutes`. Ranking needs the labels inside each file, so no item can be skipped unread.

## Why it matters
Cost grows linearly with the backlog and runs on every idle tick, even when nothing changed on the base branch.

## Next step
Read all items in one `git cat-file --batch` call, or cache the parsed items by the fetched sha, when the backlog passes about 200 items.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
