---
phase: 03-full-tick
plan: 12
subsystem: stages
tags: [verifier, stage-03, run-session, l08, agent-executor, worktree, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "AgentExecutor and agent_run primitives (03-03), closed registry and tick dispatch (03-09), report command (03-07), operator commands (03-10)"
provides:
  - "StageSpec.verifier flag; pipeline rule `verifier is only valid on an agent stage`; verify_review marked `verifier: true`"
  - "RunSession(thread_id, branch, worktree) and RunLease.session: run-scoped thread, branch and worktree"
  - "AgentExecutor(ide, source_control): verifier path starts or adopts a fresh thread on factory.yaml `verifier:` in its own worktree branched from the task branch, and removes the worktree and branch when the run ends or is cancelled"
  - "verifier_branch(task, run) = <task branch>-<run_dir>"
  - "report containment accepts the task worktree or the live run's session worktree"
affects: [03-13, 03-14]
actuals:
  tokens: 12100
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "run-scoped session on the lease: a verifier run uses RunLease.session, every other agent run uses Task.thread_id"
    - "poll core shared by both paths (_poll_thread); the verifier wrapper only swaps facts for RunFacts() and releases the session on a terminal result"
key-files:
  created:
    - tests/test_stage_verifier.py
    - docs/tech_debt/active/2026-11-09-verifier-worktree-leftovers-have-no-sweeper.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/pipeline.py
    - src/code_factory/default_pipeline.yaml
    - src/code_factory/stages/agent.py
    - src/code_factory/stages/agent_run.py
    - src/code_factory/stages/registry.py
    - src/code_factory/operations.py
    - tests/test_models.py
    - tests/test_pipeline.py
    - tests/test_report_command.py
    - tests/test_stage_agent.py
    - tests/test_tick_reconcile.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Task 1 decision (L08 conflict), resolved by the operator: option-a, a fresh verifier thread per verify run. Amends L08; plan 03-14 logs it in L24."
  - "A verifier run returns RunFacts() from start and poll, so Task.thread_id, branch and worktree stay the implementer's"
  - "Cleanup is best effort: a SourceControlError logs `verifier worktree left behind` with branch and path and the verdict still applies"
  - "A verifier lease without a session is a RunError (`verifier session missing`), not a silent Running"
requirements-completed: [STAGE-03]
duration: 40min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 12: Verifier thread on a different model Summary

**`verify_review` now runs in a fresh T3 thread on the `factory.yaml` `verifier:` model, in its own worktree branched from the task branch, and the worktree is removed when the run ends; the task thread, branch and worktree are never touched.**

## Decision (Task 1, checkpoint:decision)

Chosen by the operator before any code was written: **option-a**, "Fresh verifier thread per verify run". Evidence behind the conflict: `t3 thread send` (0.1.7) has no provider or model flag, so one thread cannot switch model per stage. Option-b (prompt-only delegation) and option-c (same model, debt) were not built; their tasks were skipped. Plan 03-14 logs the decision as part of L24 together with the L08 amendment (a task gains short-lived, run-scoped verifier threads).

## What was built

- **Model (Task 2):** `StageSpec.verifier: bool = False`, `RunSession`, `RunLease.session`. Both default off, so pinned pipelines and task.yaml files written earlier still validate. The pipeline check rejects `verifier` on a non-agent stage. The default pipeline marks only `verify_review`.
- **Executor (Task 3):** with `ctx.stage.verifier`, `prepare` refuses a missing `verifier:` block, a verifier equal to `t3` (provider and model), and a task without a branch (all `StageSetupError`, tick changes nothing). `start` finds or starts the thread on branch `verifier_branch` with `ThreadSpec(agent=AgentChoice(verifier...), worktree_base=task.branch)`, adopts a `ThreadBranchTaken` race, and returns the lease with `session`. `poll` reuses the task-thread poll core, records `session.worktree`, and on `Finished` or `RunError` calls `_release_session`. `cancel` releases the session too. `workdir` returns the session worktree, so 03-11 prices verifier usage to the task.
- **Report (Task 3):** path fields are accepted from the task worktree or the live run's session worktree; outside both is still rejected with the existing message.
- **Registry:** `AgentExecutor(ide, source_control)`.

## Task Commits

1. **Task 1: decision** - no commit (resolved: option-a)
2. **Task 2: verifier flag and run sessions** - `7de2f22`
3. **Task 3: verifier in a fresh thread, cleanup after the run** - `2c2ebd3`

## Verification

`make verify`: `1502 passed, 4 deselected` (ruff lint and format, mypy strict, import-linter, marker scan clean). New: `tests/test_stage_verifier.py` 24 tests (start, adopt, race, poll, valid verdict, cleanup failure, run error, vanished thread, question, cancel, replay, config refusals, workdir, invariant, tick-level end to end with fakes), 4 model tests, 2 pipeline tests, 3 report tests.

## Deviations from Plan

### Process

**1. RED and GREEN not committed separately.** The plan asks for `--no-verify` RED commits; this run forbids `--no-verify` and the pre-commit hook runs `make verify` (same as 03-05..03-11). Each task is one commit holding tests and implementation. No `test(03-12)` commit exists, so there is no observed RED. Executed on the main tree, not in a worktree (orchestrator instruction).

### Auto-fixed Issues

**2. [Rule 1 - Bug] Existing tick test could no longer start verify_review.** `test_a_failing_review_verdict_feeds_its_issues_to_the_next_implement_message` ran with the default config (no `verifier:`), which the new rule correctly refuses. The test now configures `t3` and `verifier` and finishes the verifier thread (`thread-2`). Behavior under test is unchanged.

**3. [Rule 3 - Blocking] Existing executor tests.** 28 call sites of `AgentExecutor(ide)` in `tests/test_stage_agent.py` took the new `source_control` argument.

### Design notes

- A target without `t3:` config cannot be compared with the verifier, so equality is only refused when both blocks exist.
- Re-polling after a crash between release and event commit finishes again with the same report; `clean_up` tolerates already-gone steps.
- On a crash replay the verifier worktree is already removed, so `workdir` points at a missing path and that run's cost reads as zero. The tick prices before any write, so the normal path is unaffected.
- A cancelled agent run cannot be interrupted (t3 has no interrupt); cancel removes the worktree under it and the thread fails on its own.
- Configuration docs for the `verifier:` block belong to 03-14; until then a pipeline using the default `verify_review` needs `verifier:` in factory.yaml or the stage cannot start (logged `stage cannot start`).

## Known Stubs

None.

## Threat Flags

None. T-03-12-01 is covered by the equal-model refusal in `prepare` and `start`, T-03-12-02 by the separate worktree branch and its removal after the run, T-03-12-03 by the verifier being a normal watchable T3 thread. T-03-12-04 (leftover worktrees) is accepted and recorded as debt.

## Debt

- Filed: `docs/tech_debt/active/2026-11-09-verifier-worktree-leftovers-have-no-sweeper.md` (nice, INDEX row added).
- Unchanged: `2026-11-06-codex-verifier-deferred` (interim stays a fresh Claude session on another model).

## Notes for later plans

- 03-14: log option-a and the L08 amendment in L24; add the I05 promotion pointer to the assumption-delta block of this plan; document the `verifier:` factory.yaml block.
- 03-13: any end-to-end rig running the default pipeline must configure `t3` and `verifier` with different models.

## Self-Check: PASSED

Commits 7de2f22 and 2c2ebd3 exist; files tests/test_stage_verifier.py and docs/tech_debt/active/2026-11-09-verifier-worktree-leftovers-have-no-sweeper.md present.
