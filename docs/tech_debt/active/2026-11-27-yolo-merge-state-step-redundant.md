# `yolo-merge-state-<k>` repeats the GitHub port's merge verdict

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0154 (cf-ports task 6, L59)
Related files:
- t3/workflows/lib/pipeline.ts
- t3/workflows/lib/policy.ts (`mergeOutcome`, `journaledMergeOutcome`)
- t3/workflows/lib/ports/github.ts (`explainMergeRefusal`)

## Context
A refused YOLO merge fails the `yolo-merge-<k>` step (T3's `act` failure can only be caught by `stepTry`); the step `yolo-merge-state-<k>` then asks the GitHub port what the refusal means and journals one verdict word. cf@5 and cf@6 runs journaled the PR's state JSON there, so `policy.mergeOutcome` (the JSON reader) and `journaledMergeOutcome` stay to replay them. The merge could return the verdict itself (`{ kind: "conflict" }`) if `act`'s failure could be caught inside the port, and the extra step and the JSON reader could go.

## Why it matters
A second read of the PR and a legacy parser kept for journals that no longer exist once the old runs end; small, but it is a step that only exists for replay compatibility.

## Next step
With the next cf version (a step change needs a new version, AGENTS.md): drop `yolo-merge-state-<k>` and `policy.mergeOutcome`'s JSON reader, and read the verdict from the merge result once the live contract (tasks 7/10) shows how T3's `pullRequests.act` failure can be caught inside a flow.
