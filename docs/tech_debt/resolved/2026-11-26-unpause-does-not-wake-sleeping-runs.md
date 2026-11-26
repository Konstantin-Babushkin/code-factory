# `cf unpause` does not wake runs already sleeping on the pause

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0137 (cf@4 waits on `cf-pause`, `cf unpause` signals each waiting run; L57)
Date: 2026-11-26
Source: T-0135; T-0134 stayed asleep ~45 min after an operator rebuild unpaused (checked live 2026-11-26)
Related files:
- t3/workflows/cf.ts:431 (`<n>/pause?` step in `runAgent`)
- t3/workflows/cf.ts:432 (`<n>/paused` sleep in `runAgent`)
- t3/bin/cf.py:137 (`cmd_unpause`)

## Context
`runAgent` reads the pause minutes in the `<n>/pause?` step and then does
`sleep("<n>/paused", "<minutes> minutes")`. That durable sleep is sized when the
step starts. `cf unpause` only deletes the `cf/pause` store entry, so a run that is
already asleep keeps sleeping until the original timer ends.

## Why it matters
After an unpause, runs idle for up to the rest of the pause (T-0134: ~45 min) with
free slots and queued work. Operators cannot restart the pipeline by unpausing.

## Next step
Replace the sleep with `wait(..., { channel: "cf-pause", timeout: "<minutes> minutes" })`
plus a re-check loop with numbered step names (new names only: in a new cf version, or
behind the existing version rules), and make `cf unpause` signal the `cf-pause` channel.
