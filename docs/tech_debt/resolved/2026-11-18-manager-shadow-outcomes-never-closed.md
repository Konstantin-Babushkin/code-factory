# Some shadow decisions never receive a human outcome and are rescanned forever

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: commit "fix(manager): close decisions that cannot get a human outcome and type the soul read errors"
Date: 2026-11-18
Source: final whole-branch review of the manager agent
Related files:
- src/code_factory/manager_run.py (`_record_human_outcomes`, `human_outcome`)
- src/code_factory/manager.py (`agreement_report`)

## Context
`human_outcome` reads only `journal[journal_len]` and records an outcome only for approve or reject. A shadow
decision on a `questions` or `needs_human` block, a gate that was held or cancelled, a gate where a hold and
resume came before the click, or a gate applied by the manager after a mode flip, never gets a
`HumanOutcomeRecord`. Each run rescans it again.

## Why it matters
The scan grows with every such record, and `manager report` shows these as "undecided by human", which
inflates that line and hides real undecided gates. The agreement numbers themselves stay correct.

## Next step
Record a terminal outcome kind for these cases (for example "other") or only scan gate-kind records, and
find the human's outcome by scanning forward from `journal_len` instead of reading one index.
