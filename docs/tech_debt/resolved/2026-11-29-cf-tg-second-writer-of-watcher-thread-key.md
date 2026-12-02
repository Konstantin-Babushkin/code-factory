# cf-tg is a second writer of the watcher thread key

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(watcher): start the shift thread under one lease shared by cf-watcher and cf-tg (T-0227, L69)
Date: 2026-11-29
Source: T-0223 (cf-tg, L68)
Related files:
- t3/workflows/lib/chat-cycle.ts (`deliver`, the `start` choice: `key.set(started.threadId)`)
- t3/workflows/lib/watcher-tick.ts (`tendThread`: the other writer of `cf/watcher/thread/<shift>/<date>`)

## Context
The key `cf/watcher/thread/<shift>/<date>` had one writer, the cf-watcher tick (L64). cf-tg starts the day's thread itself when an operator message finds none (or a gone one), because
the message may arrive with no open cron shift, where cf-watcher starts nothing. Both read the key, call `t3 thread start` and write the key in separate runs: if a cf-watcher tick and a
cf-tg cycle both see no thread in the same few seconds, two threads start for one shift and the later write wins (the other thread is left running, unreferenced).

## Why it matters
Two watcher threads on one shift could answer the same gate twice. The window is the duration of one `t3 thread start` and needs a first message of the shift to land with a cf-watcher tick (every 20 min); not seen, not impossible.

## Next step
Revisit when a double start is seen, or when cf-watcher gets a second change: move "tend the shift's thread" into one function that both workflows call under one store-guarded lease, or have cf-tg ask cf-watcher to start the thread (`t3 workflow start cf-watcher` keyed by shift and date) instead of starting it.
