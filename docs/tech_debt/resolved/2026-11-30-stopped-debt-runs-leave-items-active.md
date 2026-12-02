# A debt item whose run stopped stays in `active/` forever and is never fed again, with no signal

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: feat(cf-debt): report debt items whose run ended, never restart them (T-0237), L73
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (feeder check)
Related files:
- t3/workflows/lib/debt.ts:61
- t3/workflows/cf.ts:341
- docs/tech_debt/active/

## Context
`debtRunState` collects every run key, ended runs included, so an item started once is never started again (by design: "started items
never restart"). When that run is stopped or closed at the spec gate, nothing moves or marks the file. On origin/main 095d8d6 all four
code-factory items in `active/` are in that state: typescript-pinned-below-7 (T-0170 closed), docker-fixtures-are-hand-written
(T-0175 closed), gh-fixture-changes-requested-is-third-party (T-0159 closed), update-makefile-rule-blocks-non-host-targets (T-0230
stopped after 3 review rounds). `make debt.list` shows them as live debt, and cf-debt skips them silently.

## Why it matters
`active/` stops being the source of truth for what the feeder can still do: the watcher reads "items exist", the queue is in fact empty,
and a stopped item's finding (e.g. T-0230's review) is lost unless a person reads the run.

## Next step
Decide (operator, Lxx amending L65) what an ended unresolved debt run means: cf-debt logs each such item once and the watcher report
lists it, or the run's `onEnd` adds a `Last run: T-NNNN <status>` line via a docs PR. Then cover it with a fake-engine scenario.
