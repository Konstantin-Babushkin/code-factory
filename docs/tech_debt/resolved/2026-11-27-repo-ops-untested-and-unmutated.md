# lib/repo-ops.ts and lib/ports/engine-t3.ts are outside mutation testing and mostly outside unit tests

Severity: must
Effort: high
Status: resolved
Resolved in: cba5bb25f66dab790f6fc6cdc8b4bd3d70244abf (the refactor commit; the tests, the dropped Stryker exclusions and this move are the next commit, "test(t3): kill the mutants of repo-ops.ts and engine-t3.ts")
Date: 2026-11-27
Source: T-0147 (cf-ports task 3, L59)
Related files:
- t3/workflows/lib/repo-ops.ts
- t3/workflows/lib/ports/engine-t3.ts
- t3/stryker.config.json

## Context
cf-ports 3 moved the git, `gh` and shell helpers of cf.ts into `repo-ops.ts` unchanged in behaviour and put the real T3 engine adapter in `ports/engine-t3.ts`. Only `mergeState` polling has a test (`yolo-bugs.test.ts`); the rest (`gh` reads, and the git parts until T-0148) has none; the git parts are covered since T-0148 (`repo-ops-git.test.ts` over the fake git, the git port by its contract). Both files are excluded from Stryker (`mutate` in `t3/stryker.config.json`) because their mutants have no test to kill them. The adapter has no test at all: only `tsc` against `t3/types/t3.d.ts` and the post-merge live check cover it.

## Why it matters
A wrong branch in a rebase, push, revert or cleanup helper, or a wrong mapping in the engine adapter, is found only by a live run, the failure mode cf-ports exists to remove.

Update (T-0149, cf-ports 5): the configured shell commands moved behind `lib/ports/shell.ts` with a fake and a contract suite on real `sh`; the file is mutated by Stryker. What remains here is the `gh` helpers (git moved behind `lib/ports/git.ts` in T-0148) and the engine adapter.

Update (T-0154, cf-ports 6): the `gh` helpers moved behind `lib/ports/github.ts` (fake, recorded fixtures, contract; mutated by Stryker). `repo-ops.ts` no longer spawns anything. It is not empty: it holds the git composites (rebase, verify, e2e, red check, push, live test, revert by git, cleanup), covered by `repo-ops-git.test.ts` and the scenarios over the fakes, and the prompt and repo-config file loaders (host port, task 10). It stays excluded from Stryker until the composites have tests that kill their mutants. What remains here is that file and the engine adapter.

Update (T-0161): both files are mutated by Stryker (exclusions dropped from `t3/stryker.config.json`; threshold and coverage floor unchanged). `repo-ops-composites.test.ts` and `repo-ops-git.test.ts` cover the git composites with outcome tests over the fake git, shell, GitHub and host; `repo-ops.ts` stays (it still holds the composites), with the fetch plus worktree-add and push-or-throw steps shared and `isSha` taking `null`. `engine-t3.test.ts` covers the adapter's mapping over `tests/fakes/t3-globals.ts`. What a fake cannot show (the real runtime driving the adapter) was filed as `2026-11-27-engine-t3-runtime-behaviour-unchecked.md` and checked by the `engine` scene of `make contract.live` (T-0173).

## Next step
Revisit with cf-ports task 10 (host: the file loaders) and a mutation pass over the git composites that remain in `repo-ops.ts` (git, shell and github are done: each has a fake and a contract suite); then drop the Stryker exclusion, or delete the file if nothing is left. The engine adapter gets its contract with `make contract.live` (task 10).
