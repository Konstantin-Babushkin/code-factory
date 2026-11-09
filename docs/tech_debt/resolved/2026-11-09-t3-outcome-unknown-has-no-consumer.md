# AgentIDEOutcomeUnknown has no consumer and covers the idempotent project add

Severity: must
Status: resolved
Resolved in: plan 03-09 commit "feat(03-09): re-attach crashed starts on the next tick"
Date: 2026-11-09
Source: gap-closure re-review of 3a8b61c..c2396f9 (WR-03, IN-04)
Related files:
- src/code_factory/clients/t3.py:39 (`MUTATING_OPERATIONS`)
- src/code_factory/clients/t3.py:275-279
- src/code_factory/cli.py:348
- src/code_factory/operations.py:102

## Context
02-08 added `AgentIDEOutcomeUnknown` for timeouts on `project add`, `thread start` and `thread send`. The only mutating caller today is `Operations.init -> ensure_project`, and the CLI catches the `AgentIDEError` base class, so the operator sees the same text as for `AgentIDEUnavailable`. `project add` is idempotent (`ALREADY_EXISTS_MARKER` is handled), so "outcome unknown, do not blindly retry" is wrong for it. The `outcome unknown` warning carries only the operation, no `thread_id`/`branch`/`checkout`. `MUTATING_OPERATIONS` duplicates free-text operation literals used in the methods.

## Why it matters
The type exists but nothing honours it, so the distinction is invisible until a stage runner dispatches `start_thread`/`send` and retries blindly. Renaming an operation string would silently downgrade a mutating timeout.

## Next step
Revisit when the first stage runner calls `start_thread` or `send` (Phase 3/4). Fix: drop `project add` from `MUTATING_OPERATIONS`, put operation names in constants, log ids at the call sites, add a CLI or runner test for the new type.

## Resolution
`Tick` treats `AgentIDEOutcomeUnknown` and `AgentIDEUnavailable` as transient: the intent lease stays, nothing is counted, and the next tick re-runs `executor.start`, which adopts through `find_thread` or the lease baseline before it sends. `project add` left `MUTATING_OPERATIONS` in Phase 2. Runner tests: `tests/test_tick_crash.py` (unknown outcome after and before the send was recorded). The remaining operation-name literals are tracked in `2026-11-09-t3-operation-names-are-free-text.md`.
