# Legacy thread title match adopts a thread on the wrong branch

Severity: blocker
Effort: low
Status: resolved
Resolved in: commit "fix(t3): verify the thread branch before adopting a legacy-titled thread"
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/clients/t3.py:599
- src/code_factory/stages/agent.py:137
- tests/test_t3_client.py:311

## Context
`T3Client._thread_on_branch` checks the whole thread list for a legacy title whose first word is the expected branch, then returns its id without checking the thread's actual branch. A stubbed list containing `cf/T-0001 discuss` with `show` reporting `cf/unrelated` still made `find_thread` return that id; `show` was never called. `AgentExecutor._adopt_thread` then accepts the id and records its worktree as the task worktree.

## Why it matters
A renamed or stale unrelated thread can be adopted as the task's own. Later stage messages and worktree operations may target the wrong branch, violating task isolation and replay safety.

## Next step
Validate the actual branch with `show` for legacy title matches, as the task-number path already does. Add a test where legacy title matches but shown branch differs.
