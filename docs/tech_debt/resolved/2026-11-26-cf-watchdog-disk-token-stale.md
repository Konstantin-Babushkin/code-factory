# cf-watch lacks the v1 disk, T3-token and image-stale checks

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0106 (squash-merged PR "T-0106: cf-watch: immediate alerts for new questions, reminders within working hours"); cf-watch checks disk and image lag, the token, tick and daemon parts are moot, as this item says
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/watchdog_checks.py:317 (`disk_low`), :287 (`t3_token`), :333 (`runner_stale`, L31)
- src/code_factory/watchdog_checks.py:115 (`tick_silent`), :303 (`thread_missing`), :351 (`daemon_restarted`)
- t3/workflows/cf.ts (cf-watch: paused runs and stale questions only)

## Context
v1's watchdog alerted on low disk, on a failed T3 MCP token mint (the token v1's live thread status used, L29), on an image that lagged `origin/main` for over 2 hours (a failed or skipped L31 update), and on a silent tick. cf-watch only alerts on paused runs and stale questions. The token, daemon and tick checks are moot (cf@2 runs inside T3 and mints no token); disk and image-stale are not.

## Why it matters
A full disk stops every worktree and the T3 DB; a skipped or rolled-back image update (`infra/factory/update.sh` skips on infra diffs) goes unnoticed.

## Next step
Add disk-free and image-stale checks to cf-watch as pure functions in `lib/policy.ts`. The image-stale check needs the image revision inside the container (an env var from the build arg) and an `origin/main` fetch.
