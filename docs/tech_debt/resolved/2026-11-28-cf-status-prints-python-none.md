# `cf status` prints `pr=None revert=None` for a hold without PRs

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0221 commit "fix(cf): cf status omits unset pr and revert on a hold line"
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T23:29Z
Related files:
- t3/bin/cf/holds.py:46

## Context
`format_hold_line` interpolates `hold.pr` and `hold.revert_pr` directly, so a hold set by `cf hold` (both null) prints
Python's `None`. Checked by hand: `cf status` shows
`code-factory-smoke  since ...  draining for L61 host-docker migration (operator approved 2026-11-28)  pr=None  revert=None`.

## Why it matters
Leaks the implementation language into operator output and adds noise to every status read of a manual hold.

## Next step
Print the `pr=`/`revert=` parts only when set; update the hold-line test.
