# A stage that cannot start leaves an empty run dir per tick

Severity: nice
Status: resolved
Resolved in: plan 03-09 commit "feat(03-09): dispatch every stage kind through the closed registry"
Date: 2026-11-09
Source: plan 03-01 (Tick._prepare)
Related files:
- src/code_factory/tick.py (_prepare)
- src/code_factory/task_store.py (create_run_dir)

## Context
`Tick._prepare` creates `runs/NN-<stage>` before `executor.prepare` can raise
`StageSetupError` (for example `target.checkout` unset). The task stays queued,
so every tick creates another empty numbered run dir.

## Why it matters
Cosmetic litter and a growing run counter while the config stays broken. No
state is corrupted: the dirs are empty and the lease is only saved after
`prepare` succeeds.

## Next step
Revisit with plan 03-09 (executor error handling): either run the setup checks
before `create_run_dir`, or remove the empty dir when setup fails.

## Resolution
`Tick._prepare` renders the message first (a missing consumed artifact creates nothing) and removes the empty run dir through `TaskStore.remove_empty_run_dir` when `executor.prepare` refuses or the IDE is unavailable.
