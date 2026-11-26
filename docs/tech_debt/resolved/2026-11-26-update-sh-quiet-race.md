# update.sh can restart T3 while a new agent turn starts

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: dac4c7f, T-0120 (update.sh sets `cf pause` before the quiet wait and removes only the pause it set, same reason and same expiry)
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- infra/factory/update.sh (`is_quiet`, then `factory_up`)
- src/code_factory/cli.py (v1 `drain` / `undrain`, L33), used by update.sh until L52

## Context
v1's update drained the conveyor so nothing new started before the restart. cf@2 has no drain, so update.sh builds first, waits until no cf run runs a code step or waits on an agent turn, then restarts. A run can start a turn in the seconds between the check and `factory.up`. While runs keep agents busy back to back the update can also time out every hour.

## Why it matters
A restart in the middle of a turn may cut it off; how T3 replays an agent step cut by a restart is unverified.

## Next step
Use `cf pause` as the drain (pause, wait for quiet, restart, unpause, but never unpause a pause the operator set), or verify that T3 resumes a cut agent turn and drop the agent-wait check.
