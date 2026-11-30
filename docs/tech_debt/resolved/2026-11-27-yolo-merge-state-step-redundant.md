# `yolo-merge-state-<k>` and the legacy state-JSON reader stay only for cf@6 and cf@7 replay

Severity: nice
Effort: low
Status: resolved
Resolved in: refactor(cf): keep only cf@8, drop cf@6 and cf@7 and their legacy merge path (T-0232, L72)
Date: 2026-11-27
Source: T-0154 (cf-ports task 6, L59)
Related files:
- t3/workflows/lib/pipeline.ts
- t3/workflows/lib/policy.ts (`mergeOutcome`, `journaledMergeOutcome`)
- t3/workflows/lib/ports/github.ts (`explainMergeRefusal`)

## Context
cf@8 (L62, T-0182) merges in one step: `GitHubPort.mergeInOneStep` catches the refused `act` inside the step (`engine.attempt`, probed live) and journals the verdict in `yolo-merge-<k>`; cf@8 has no `yolo-merge-state-<k>`. cf@6 and cf@7 keep the two-step `GitHubPort.merge`, `policy.journaledMergeOutcome` and the state-JSON reader `policy.mergeOutcome`, because their live runs journaled those steps and a live version's steps cannot change.

## Why it matters
Until cf@6 and cf@7 have no unfinished run, the port keeps two ways to merge and the pipeline names the legacy step.

## Next step
When `cf ls --all` shows no unfinished cf@6 or cf@7 run: delete their registrations and snapshots, the `merge` method of `GitHubPort` (and its fake), `MergeSteps`, `policy.journaledMergeOutcome`, `policy.mergeOutcome` and its table test, the `hasOneStepMerge` switch and the `yolo-merge-state-<k>` branch of `pipeline.ts`.
