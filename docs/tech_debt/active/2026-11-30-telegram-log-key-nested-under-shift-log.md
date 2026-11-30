# The cf-tg log key sits under the watcher's shift log key, so a prefix read returns the wrong array

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (shift log overwritten)
Related files:
- t3/workflows/lib/tg.ts:182
- .ai_skills/watcher/SKILL.md (section 4)

## Context
`chatLogKey` is `cf/watcher/log/<shift>/<date>/telegram`, a child of the watcher's own `cf/watcher/log/<shift>/<date>`. `t3 workflow store list`
matches by prefix and has no exact get. On 2026-11-30 the watcher read its log with `store list <key> | tail -1`, got the telegram array, and every write
from 02:53Z to 08:32Z replaced its log; it was rebuilt by hand from the thread. The skill now says to take the line after the exact key (same PR).

## Why it matters
The shift log is the watcher's only durable memory (a restarted thread and the next shift read it). A second key under the same prefix makes the
natural read silently wrong.

## Next step
Move the bridge's key out of the prefix (e.g. `cf/watcher/telegram/<shift>/<date>`), keeping a read of the old key for the current shift; update the
skill's section 4 and the cf-tg tests.
