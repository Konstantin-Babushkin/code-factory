# A crash between prompt.md and the intent save leaves an orphan run dir

Severity: must
Effort: high
Status: active
Date: 2026-11-09
Source: plan 03-09 (Tick._prepare ordering)
Related files:
- src/code_factory/tick.py (`_prepare`, `_dispatch`)
- src/code_factory/task_store.py (`create_run_dir`, `count_runs`)

## Context
`_prepare` creates `runs/NN-<stage>` and writes `prompt.md` (and `review.md`) before `_dispatch` saves the intent lease. A crash in that gap leaves a numbered run dir that no lease points to; the next tick creates a new one. No dispatch is lost or doubled, because nothing was sent.

Seen again 2026-11-10: 03-REVIEW IN-06: `count_runs` over-counts the run count in the PR body's "Cost $cost over $attempts runs" line after such a crash.

## Why it matters
`count_runs` counts the orphan, so the "N runs" line of the PR body can be one too high after such a crash. The run numbering also skips a number. Cosmetic.

## Next step
Revisit if the run count is shown anywhere that matters more than the PR body. Fix options: have `count_runs` count leases from the journal, or delete a run dir without a `report.json` and without a lease at the start of a tick.
