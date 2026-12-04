# cf merge-batch refuses a repo with runtime.enabled: the per-run post-merge live check would run after every skipped merge

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-12-04
Source: `cf merge-batch` task (L82)
Related files:
- t3/workflows/lib/merge-batch-plan.ts (`configRefusals`)
- t3/workflows/lib/pipeline.ts (`postMergeCheck`, `mergedOnGitHub`)

## Context
With `runtime.enabled` on, every cf run that learns its PR is merged (`mergedOnGitHub`, after `cf-pr-sync`) runs the L61 post-merge live check of the product on the merged base, with that
task's own acceptance criteria. After a batch of `[skip ci]` merges that is one live check per task, each before or during the chunk's deploy, which is exactly what L82 must not do.
So the batch refuses such a repo before it merges anything. miracare_monorepo is not affected while its `runtime.enabled` is off.

## Why it matters
A repo that turns the runtime check on can no longer batch-merge: back to one deploy per PR.

## Next step
A new cf version whose review wait does not run `postMergeCheck` for a PR that a batch merged (the run learns it from a store key the batch writes), and the batch runs the checks after the deploy, or
one product check for the chunk. Needs a decision-log entry (L61, L82). Revisit when a runtime repo needs batch merges.
