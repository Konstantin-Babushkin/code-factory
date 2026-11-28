# The cf-watch "once" ledger keys are never pruned

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): prune the cf-watch once ledger keys that can no longer alert
Date: 2026-11-28
Source: cf watcher, day shift 2026-11-28 (feeder empty, code review)
Related files:
- t3/workflows/cf-watch.ts:155
- t3/workflows/cf-watch.ts:157
- t3/workflows/cf-watch.ts:237
- t3/workflows/cf-watch.ts:258

## Context
`pass.once(key, text)` writes `cf/alerts/<key>` and never deletes it: one `image/<sha>` key per origin/main commit
(cf-watch.ts:237), one `run/<id>/stopped` or `run/<id>/paused-<slug>` key per run (cf-watch.ts:155, 157). Only the
`q/` entries are cleaned when their run ends (cf-watch.ts:140). On 2026-11-28 `t3 workflow store list cf/alerts/`
held 88 keys, over 60 of them `image/<sha>` going back to 2026-11-26.

## Why it matters
The ledger grows with every commit and every ended run, forever. `cf status` prints all of it (see
2026-11-28-cf-status-dumps-whole-store.md), and every pass that lists the prefix reads more.

## Next step
Prune `once` keys older than the window that can still re-alert (stopped runs: `STOPPED_WINDOW_MS`; images: keys
whose sha is not the current head), as a pure `prunableLedgerKeys` in lib/watch.ts with a table test.
