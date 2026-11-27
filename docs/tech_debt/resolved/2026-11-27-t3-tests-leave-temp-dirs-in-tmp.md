# t3 test suites leave their mkdtemp directories in /tmp

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0172 commit "test(t3): remove the temp directories the suites make"
Date: 2026-11-27
Source: T-0168 (the Stryker run that wiped /tmp)

Related files:
- t3/tests/contract/git.contract.ts (cf-git-contract-*)
- t3/tests/spend.test.ts (cf-spend-*)
- t3/tests/t3cli.test.ts, t3/tests/notify-contract.test.ts, t3/tests/shell-contract.test.ts (cf-t3cli-*, cf-notify-*, cf-shell-*)
- t3/tests/yolo-bugs.test.ts (cf-path-*)

## Context
T-0168 made every `createRepoOps` test use a tempDir it removes (`tests/fakes/temp-dirs.ts`). Other suites still `mkdtemp` under the real `/tmp` and never remove the directories: one full `make t3.mutation` run added about 1,100 of them (cf-spend 606, cf-git-contract 228, cf-t3cli 177, cf-shell 36, cf-notify 36). Mutant test processes that Stryker kills on a timeout also skip their cleanup, so some leftovers are unavoidable there (cf-world-* ~36 per run).

## Why it matters
None of them is deleted by code, so there is no data-loss risk, but `/tmp` of the factory container fills with thousands of directories, and they hide real `cf-live-*` / `cf-red-*` run directories from a glob check.

## Next step
Move these suites to `makeTempDir` plus `after(removeTempDirs)`; consider removing leftovers older than a day at container start.
