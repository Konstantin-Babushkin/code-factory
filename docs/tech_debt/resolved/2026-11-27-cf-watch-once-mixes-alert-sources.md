# cf-watch `watchOnce` runs seven alert sources in one 130-line body with a copied transition block

Severity: nice
Effort: low
Status: resolved
Resolved in: 481a8a84d6212a6141094217968e742fc52c4a32 (refactor(cf-watch): one named Effect per alert source and one transition rule)
Date: 2026-11-27
Source: night debt audit 2026-11-27
Related files:
- t3/workflows/cf-watch.ts:80
- t3/workflows/cf-watch.ts:154
- t3/workflows/cf-watch.ts:167
- t3/workflows/cf-watch.ts:183
- t3/workflows/cf-watch.ts:190
- t3/workflows/cf-watch.ts:193

## Context
`watchOnce` (cf-watch.ts:80-209) is one Effect that handles, in order: open questions and reminders, stopped and
paused runs, the usage pause, repo holds, workflow load failures, low disk, and image lag. Each section reads the
store, decides and sends inline.

The "transition → ledger" block is copied three times, for pause (cf-watch.ts:154-155), holds (cf-watch.ts:167-168)
and disk (cf-watch.ts:183-184):
`if (move === "none") { if (prev !== now) set(now) } else if (yield* deliver(text)) set(now)`.

The image-lag section reads the untyped repo config with `String(home.project)` and
`String(home.baseRef ?? "main")` (cf-watch.ts:193-197) instead of a decoded type. The pure decisions are covered in
lib/watch.ts. The wiring in watchOnce has no test.

## Why it matters
A new alert source makes the function longer again. A fix to the ledger rule (for example, the record-only-on-accept
rule) has to be made in three places that can drift apart. CODING_VALUES flags this as mixed responsibilities plus
duplicated logic.

## Next step
Inside cf-watch.ts, extract one helper `recordTransition(key, move, now, text)` for the copied block. Split each
section into its own named `Effect` function (`questionAlerts`, `runAlerts`, `pauseAlert`, `holdAlerts`,
`loadAlerts`, `diskAlert`, `imageAlert`), and have watchOnce call them in order and collect `lines`. Read
`project`/`baseRef` through the decoded repo config type instead of `String(...)`. cf-watch@1 keeps one step,
`watch`, and only its inside changes, so there is no version bump and replay is unaffected. Gate: `make verify`.
