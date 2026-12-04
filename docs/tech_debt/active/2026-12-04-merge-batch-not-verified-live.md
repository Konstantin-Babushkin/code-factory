# cf merge-batch has not run against live GitHub: skip-ci, dispatch and the squash message are assumptions

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-12-04
Source: `cf merge-batch` task (L82); the operator forbade a live merge to prod main
Related files:
- t3/workflows/lib/ports/github.ts (`mergeWithMessage`, `dispatchWorkflow`, `listWorkflowRuns`)
- t3/tests/github-batch.test.ts
- t3/tests/live/ (the `make contract.live` scenes)

## Context
Only the reads (`pr view`, the PR files) are recorded from live `gh` (2.106.0). The writes are checked against `gh <cmd> --help` and a stand-in `gh`. Not seen live: that GitHub honours `[skip ci]` in the
body of a squash message created with `--subject --body`, that a dispatch lists a run `gh run list --event workflow_dispatch --branch main` finds within the wait, and that the `paths:` filter reads
the squash commit alone. The `contract.live` scenes (code-factory-smoke) have no scene for them.

## Why it matters
If `[skip ci]` is ignored every merge deploys as before (no harm, no gain); if a dispatched run is never listed the batch stops with a hold after the wait; if the marker works but the dispatch finds nothing, merged code is
not deployed and the plan said it would be.

## Next step
Add a `contract.live` scene on code-factory-smoke with a push workflow (paths filter) and a `workflow_dispatch`: merge two PRs with the marker, see no run, dispatch, find the run, check the merge messages. Before
the first batch on a repo that deploys production. Operator step: the smoke repo needs the workflow.
