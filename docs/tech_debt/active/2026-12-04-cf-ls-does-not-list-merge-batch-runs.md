# cf ls and cf status do not show cf-merge-batch runs

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-12-04
Source: `cf merge-batch` task (L82)
Related files:
- t3/bin/cf/runs.py (`cf_runs`)
- t3/bin/cf/cli.py (`cmd_ls`)

## Context
`cf ls` keeps runs of workflow `cf` only. A batch is a run of `cf-merge-batch`; the operator follows it with `cf show <run id>` (printed by `cf merge-batch`) or `t3 workflow list`.

## Why it matters
A forgotten batch that waits on a deploy is not in the list a person looks at.

## Next step
Let `cf ls` include `cf-merge-batch` runs (workflow name column), with a table test in `tests/test_cfpkg_runs.py`.
