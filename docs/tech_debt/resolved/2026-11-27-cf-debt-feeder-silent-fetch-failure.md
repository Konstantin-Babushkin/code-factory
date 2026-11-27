# cf-debt feeder ignores a failed fetch or listing and never decodes its `debt` config

Severity: must
Effort: low
Status: resolved
Resolved in: T-0184 commit "fix(cf-debt): log and skip a repo whose debt config, fetch or listing fails"
Date: 2026-11-27
Source: night debt audit 2026-11-27
Related files:
- t3/workflows/cf.ts:288
- t3/workflows/cf.ts:298
- t3/workflows/cf.ts:300
- t3/workflows/cf.ts:303
- t3/workflows/cf.ts:305
- t3/workflows/cf.ts:314
- t3/workflows/lib/debt.ts:58
- t3/workflows/lib/debt.ts:59

## Context
`debtOnce` (cf.ts:293) is the cf-debt feeder body. Four problems:

- `DebtCfg` is declared as a Schema (cf.ts:288), but the config is never decoded with it. cf.ts:298 casts it instead:
  `raw.debt as typeof DebtCfg.Type | undefined`. Then `config as unknown as Cfg` (cf.ts:301) casts the rest. A typo
  such as `"maxQueued": "2"` or a missing `dir` reaches `debtToStart` and `git.listFiles` unchecked.
- `git.fetchBase(...)` returns a `GitStep` (ports/git.ts:54), and cf.ts:300 throws it away. A failed fetch is not
  logged, and the feeder ranks a stale `origin/<baseRef>`.
- A failed `git.listFiles` becomes `[]` (cf.ts:303) with no log line. The step then returns "nothing to feed", the
  same result as an empty debt dir.
- The queued count and the started-key set (cf.ts:305-306) are pipeline decisions that live in cf.ts, which should
  only wire steps (AGENTS.md project invariants). `debtToStart` takes 7 positional arguments (debt.ts:59; called at
  cf.ts:314), above the >5-args limit in CODING_VALUES. Its comment "like the Python feeder" (debt.ts:58) points at
  the v1 runner that L52 removed.

## Why it matters
The debt feeder is what keeps the conveyor busy when the queue is empty. Today a broken fetch, a bad `debt` block or
an unreadable tree is reported as "nothing to feed". The operator cannot tell "no debt" from "feeder broken", and
cf-watch does not alert on it.

## Next step
Decode `raw.debt` with `Schema.decodeUnknownEither(DebtCfg)`. On a bad block, log a warning naming the repo and skip
that repo. Log a warning on a failed `fetchBase` and on a failed `listFiles`, with the reason. Move the queued count
and the started keys into a pure helper in lib/debt.ts. Change `debtToStart` to take one typed struct
(`{ files, texts, startedKeys, keyOf, queued, maxQueued, prefer }`), and update t3/tests/debt.test.ts. Add table tests
for the new helper. Fix the stale comment. cf-debt is version 1 with one step `feed`; only the code inside the step
changes, so no version bump is needed. Gate: `make verify`.
