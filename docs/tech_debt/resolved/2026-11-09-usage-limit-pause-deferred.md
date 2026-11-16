# Usage-limit detection and global pause are deferred

Severity: must
Effort: high
Status: resolved
Resolved in: T-0045 commit "feat(tick): pause dispatch on a usage limit hit"
Date: 2026-11-09
Source: plan 03-11 (cost and budgets, D-14, TICK-08)
Related files:
- src/code_factory/tick.py (`_reconcile`, `_apply_failure`)
- src/code_factory/clients/claude_usage.py
- src/code_factory/clients/t3.py

## Context
D-14: there is no text detection against output nobody has seen. A run that hits a model usage limit is an ordinary stalled or failed run: it counts an attempt and backs off like any other. The global-pause half of TICK-08 (stop dispatching until the limit resets) leaves Phase 3. Cost budgets (per task, per day) are in place and are computed from tokens times configured prices; they do not know about a provider's own rate or usage limits.

## Why it matters
While a limit holds, every dispatched run fails and burns an attempt; tasks reach `failed` after `max_attempts_per_stage` although nothing is wrong with them, and the operator must `retry` them.

## Next step
Trigger: first real limit hit. Then record the thread output and the T3 thread status of that run, add a typed detection in the usage or T3 client (the vendor text stops there), and let tick pause every dispatch until the limit resets, with an alert.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
