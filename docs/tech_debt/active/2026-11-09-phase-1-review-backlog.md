# Phase 1 code review backlog (WR-03, 05..08, 11 and info items)

Severity: must
Effort: high
Status: active
Date: 2026-11-09
Source: phase 1 code review (`.planning/phases/01-lifecycle-rewrite/01-REVIEW.md`); claims are from reading code, not reproduced except where noted in 01-VERIFICATION.md
Related files:
- src/code_factory/lifecycle.py:442 (WR-03 WIP cap blocks rework tasks bounced by on_fail/on_reject), :193 (WR-11 auto gate hardcodes lower-is-better), :160-165 (IN-01 stale last_error)
- src/code_factory/prompts/*.md (WR-05 hardcoded stage ids; `code-factory report` command does not exist yet)
- src/code_factory/operations.py:201-204 (WR-06 reject notes go to brief.md but `implement` consumes only spec and plan), :83-88 (WR-08 non-ASCII title gives misleading error), :96-98 (IN-06 bare ValidationError)
- src/code_factory/pipeline.py:132, :324-332 (WR-07 pinned-pipeline revalidation depends on pydantic attributes)
- src/code_factory/models.py:195-199 (IN-04 unbounded config numbers), :99, :104 (IN-07 decision ids in messages)
- tests/test_architecture.py:89-93 (IN-02 status guard bypassed by import alias)
- src/code_factory/task_store.py:108-111 (IN-05 atomic write resets mode to 0600)

## Context
Eleven warnings and seven info items from the phase review that are not covered by their own debt file. WR-09 (notes before save) and WR-10 (partial journal line) are already tracked in `2026-11-06-task-store-crash-windows.md`. Most relevant to Phase 3: WR-06 (reviewer notes may reach no one) and WR-05 (prompts call a missing command).

## Why it matters
WR-03 and WR-06 are behavior gaps once Phase 3 runs real tasks; WR-07 can make in-flight tasks unreadable after a dependency upgrade; the rest are hygiene.

## Next step
Triage at Phase 3 discuss: pull WR-03, WR-05, WR-06 into the plan; split the remainder into separate items when each is picked up.
