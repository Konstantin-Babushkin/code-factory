# `update.sh` skips the image update for Makefile changes to targets that never run on the host

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-29
Source: cf watcher day shift 2026-11-29 ([IMG] alert, 26 commits behind)
Related files:
- infra/factory/makefile_scope.awk
- infra/factory/update.sh:200
- infra/factory/sync_root.sh
- docs/architecture/decision_log.md (L52 "Update skips narrowed", L66)

## Context
The update (L52, amended 2026-11-27) and the root sync (L66) skip any diff whose `Makefile` part changes more than the `t3.*` targets.
Checked by hand on 2026-11-29: `git diff -U0 <c>~1 <c> -- Makefile | awk -f infra/factory/makefile_scope.awk` prints `other` for
fb92b55 (#155, instance selector), 7357343 (#161, watcher), 55d624d (#180, `worktree.new`) and 530cb0b (#181, `verify`). Of these only
the `factory.*` / instance-selector lines run on the host; `worktree.*`, `verify` and the lint targets run in the container or in a worktree.
The image stayed at 6da9cee from 2026-11-28 ~02:04Z until a manual rebuild on 2026-11-29 02:16Z (26 commits behind).

## Why it matters
Most merges touch the Makefile, so the automatic update rarely fires and the operator rebuilds by hand; since L66 the same rule also
stops the root checkout's fast-forward, so the root drifts again.

## Next step
Decide (operator, new Lxx amending L52/L66) which Makefile parts are host-side (`factory.*`, `instance.guard`, the instance selector
variables) and classify only those as `other`, failing closed on anything unparsable. Fake-host tests for each class.
