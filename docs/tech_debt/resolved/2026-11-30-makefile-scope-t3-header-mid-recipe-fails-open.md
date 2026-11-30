# `makefile_scope.awk` prints `t3-only` when a `t3.*` header is inserted inside a host recipe

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(infra): read the new Makefile so a t3 header cut into a host recipe is told from an appended t3 target (T-0242)
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (feeder empty; same class as the T-0230 review finding)
Related files:
- infra/factory/makefile_scope.awk:50
- infra/factory/update.sh:209
- infra/factory/sync_root.sh:45
- tests/test_infra_update.py

## Context
An added unindented line is classified only by its own text: `is_t3_header(text)` sets `in_t3 = 1` (line 50) even when the hunk's
function context is a non-t3 target. Inserting `t3.x:` between two recipe lines of `factory.up` moves the following recipe lines out of
`factory.up`, yet the script prints `t3-only`. Checked by hand on 2026-11-30 with real git on a throwaway repo:
`factory.up: instance.guard / echo a / echo b` -> insert `t3.x:` after `echo a`; `git diff -U0 -- Makefile` gives
`@@ -2,0 +3 @@ factory.up: instance.guard` / `+t3.x:`, and the awk prints `t3-only`, though `factory.up` lost `echo b`.

## Why it matters
The header comment promises fail-closed. `update.sh` and `sync_root.sh` then update automatically while a host-side recipe changed, the
exact case L52/L66 keep for a person.

## Next step
When the hunk context is not a t3 target and an added or removed unindented line (header or assignment) sits between recipe lines of
that context, print `other`. Add real `git diff -U0` table cases (header inserted mid host recipe; host header removed after a t3
recipe) to `tests/test_infra_update.py`.
