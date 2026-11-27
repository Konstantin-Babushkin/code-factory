# lib/repo-ops.ts and lib/ports/engine-t3.ts are outside mutation testing and mostly outside unit tests

Severity: must
Effort: high
Status: active
Date: 2026-11-27
Source: T-0147 (cf-ports task 3, L59)
Related files:
- t3/workflows/lib/repo-ops.ts
- t3/workflows/lib/ports/engine-t3.ts
- t3/stryker.config.json

## Context
cf-ports 3 moved the git, `gh` and shell helpers of cf.ts into `repo-ops.ts` unchanged in behaviour and put the real T3 engine adapter in `ports/engine-t3.ts`. Only `mergeState` polling has a test (`yolo-bugs.test.ts`); the rest (rebase, verify, push, live test, revert by git, cleanup, `gh` reads) has none, and both files are excluded from Stryker (`mutate` in `t3/stryker.config.json`) because their mutants have no test to kill them. The adapter has no test at all: only `tsc` against `t3/types/t3.d.ts` and the post-merge live check cover it.

## Why it matters
A wrong branch in a rebase, push, revert or cleanup helper, or a wrong mapping in the engine adapter, is found only by a live run, the failure mode cf-ports exists to remove.

Update (T-0149, cf-ports 5): the configured shell commands moved behind `lib/ports/shell.ts` with a fake and a contract suite on real `sh`; the file is mutated by Stryker. What remains here is the git and `gh` helpers and the engine adapter.

## Next step
Revisit with cf-ports tasks 4 (git), 6 (github), 10 (host) and the engine contract: each replaces its part of `repo-ops.ts` by a port with a fake, recorded fixtures and a contract suite, then drops the Stryker exclusion; the adapter gets its contract with `make contract.live` (task 10).
