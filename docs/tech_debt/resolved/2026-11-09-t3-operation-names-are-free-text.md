# T3 operation names are free-text literals duplicated in MUTATING_OPERATIONS

Severity: nice
Effort: low
Status: resolved
Resolved in: commit "refactor(t3): name mutating operations once and log their context" (T-0033)
Date: 2026-11-09
Source: plan 03-09 (closing the outcome-unknown consumer debt)
Related files:
- src/code_factory/clients/t3.py:39 (`MUTATING_OPERATIONS`)
- src/code_factory/clients/t3.py:166 and :200 (`operation = "thread start"`, `"thread send"`)

## Context
`MUTATING_OPERATIONS` lists the operation names as string literals that the methods repeat. The timeout classification compares the strings, and the "outcome unknown" warning carries only the operation, no thread id or branch.

## Why it matters
Renaming an operation string in one place silently turns a mutating timeout into a plain `AgentIDEUnavailable`. The tick treats both errors as transient and every start is replay-safe, so no double send follows today; only the error type and the log line lose the "outcome unknown" signal that a future caller may rely on.

## Next step
Name the operations once (constants used by both the methods and the set) and log `thread_id` or `branch` in the warning. Revisit when the T3 client is next touched.
