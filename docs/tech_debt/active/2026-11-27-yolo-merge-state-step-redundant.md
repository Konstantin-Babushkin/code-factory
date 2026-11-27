# `yolo-merge-state-<k>` and the legacy state-JSON reader exist only for replay compatibility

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
`GitHubPort.merge` runs the step `yolo-merge-<k>` (a try: T3's `act` failure can only be caught by a step) and, after a refusal, the step `yolo-merge-state-<k>`, and returns `merged` / `conflict` / `failed` as a value. The second step exists because cf@5 and cf@6 runs journaled the PR's state JSON under that name before the port: the name, kind and type of a live version's steps cannot change. It now journals a verdict word (`conflict`, `merged`, `other`), and `policy.mergeOutcome` (the JSON reader) stays to replay old journals.

## Why it matters
A step and a legacy parser kept only for replay compatibility, and a port that knows the names of the pipeline's steps.

## Next step
With the next cf version (a step change needs a new version, AGENTS.md): once the live contract (tasks 7/10) shows how T3's `pullRequests.act` failure can be caught inside a flow, let `merge` classify the refusal in one step and drop `yolo-merge-state-<k>`, `mergeVerdictText`, `journaledMergeOutcome` and the JSON reader.
