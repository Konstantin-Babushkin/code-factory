# `makefile_scope.awk` passes a `t3.*` header whose prerequisites run `$(shell)` on the host

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0246
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (T-0245 review finding, checked against origin/main)
Related files:
- infra/factory/makefile_scope.awk:85
- infra/factory/update.sh:213
- infra/factory/sync_root.sh

## Context
make expands rule prerequisites and immediate assignments (`:=`, `::=`, `!=`) while it reads the Makefile, so any host `make factory.*`
call runs them. The awk classifies an added header only by its name (`is_t3_header(text)`, line 85), so a `t3.*` header with a
`$(shell ...)` prerequisite is `t3-only`. Checked by hand on 2026-11-30 (origin/main bf40e2a, awk from T-0242): throwaway repo, add
`t3.x: $(shell echo C >> log)`; diff + `=== new Makefile ===` block through the awk prints `t3-only`; `make factory.up` then writes `C` to `log`.
T-0245 (run e3a73d49c4d6cddc525b951ba882065a) was stopped for the same class in its new rule.

## Why it matters
With yolo merge (L62) such a line reaches the root checkout through sync_root.sh and runs on the host at the next timer `make`,
with no person in the loop: the exact case L52/L66 keep for a human.

## Next step
Classify as `other` any added or removed line holding `$(` or `${` outside an indented recipe line, and any `!=`, `:=` or `::=` assignment.
Real `git diff -U0` table cases in `tests/test_infra_update.py` for each.
