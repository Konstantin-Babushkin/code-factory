# cf-debt starts cf runs with a repo config cast, never decoded

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-28
Source: night debt audit 2 (2026-11-28)
Related files:
- t3/workflows/cf.ts:340
- t3/workflows/cf.ts:341
- t3/workflows/cf.ts:342
- t3/workflows/cf.ts:364
- t3/workflows/cf.ts:113

## Context
T-0184 made `debtOnce` decode the `debt` block (`readDebtCfg`, cf.ts:319), but the rest of the repo config is still
cast: `const cfgv = config as unknown as Cfg` (cf.ts:341). `cfgv.project` and `cfgv.baseRef` go straight into
`git.fetchBase` (cf.ts:342), and `cfgv` becomes the `config` of the started cf run (cf.ts:364), whose payload schema
is `TaskV7` / `RepoConfigV7` (cf.ts:113). ASSUMPTION: T3 `start` rejects a payload that fails the schema by failing
the effect; if so, one repo with a typo (e.g. `"maxRunning": "2"`) fails the whole `feed` step and starves every other
repo; if not, the run starts with a config its own schema rejects.

## Why it matters
Untyped boundary on the path that keeps the conveyor busy (CODING_VALUES: validate at the boundary, trust after). A bad
repo config is not reported as such; the operator sees a failed cf-debt run or a broken cf run instead.

## Next step
Decode `config` with `Schema.decodeUnknownEither(RepoConfigV7)` (as `readDebtCfg` does for `debt`); on failure log
`debt feed skipped: <repo>: bad repo config: <reason>` and `continue`. Code inside the `feed` step only, no version
bump. Gate: `make verify`.
