# An expired `cf/pause` key is never removed, so `cf status` prints it for days

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: commit "fix(cf): report an expired pause as not paused in cf status"
Date: 2026-11-29
Source: cf watcher day shift 2026-11-29
Related files:
- t3/bin/cf/pause.py:49
- infra/factory/update.sh:103

## Context
`t3 workflow store list cf/pause` on 2026-11-29T04:40Z still returns `{"until":"2026-11-28T12:15:57.113604+00:00","reason":"factory-update"}`,
16 h after it expired, and every `cf status` prints `pause expired ... factory-update`. `update.sh`'s `release_pause` removes only a pause
that is still its own and live; nothing removes one that ran out. An expired pause has no effect on runs.

## Why it matters
Noise on every status read; a reader has to know that `pause expired` means "no pause" (the watcher logged it as a question twice).

## Next step
Have `cf status` (or `cf unpause`'s read path) omit an expired pause, or have the pause reader delete it, with a test. Revisit if nothing
else reads the key.
