# cf@2 does not keep base-owned paths at the base version (L39)

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: dropped by the operator for now; kept as idea docs/ideas/2026-11-26-cf-base-owned-paths.md
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/stages/publish_pr.py:78 (`_restore_base_owned`)
- src/code_factory/clients/git.py:338 (`restore_paths`)
- src/code_factory/models.py (`target.base_owned_paths`)

## Context
v1 restored `target.base_owned_paths` (here `.planning/STATE.md`) to the base sha before publishing, so parallel `/gsd-quick` PRs did not conflict on it. cf@2 prompts do not run gsd, so nothing rewrites that file per task today.

## Why it matters
If a prompt or tool starts rewriting a shared file in every task again, parallel PRs conflict after the first merge.

## Next step
Revisit when two cf@2 PRs conflict on the same bookkeeping file. Port as a `baseOwnedPaths` repo-config list restored in the publish step.
