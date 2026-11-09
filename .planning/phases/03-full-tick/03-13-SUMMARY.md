---
phase: 03-full-tick
plan: 13
subsystem: tick
tags: [e2e, observability, structured-logs, redaction, fakes, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "tick dispatch and reconcile (03-09), operator commands (03-10), PR gate, budgets and cost (03-11), verifier thread (03-12)"
provides:
  - "tests/test_e2e_pipeline.py: one scripted run of the shipped default pipeline to a draft PR at the review gate, the reject loop with $feedback, merge to done with clean_up, and an override pipeline with an auto gate and a gate-none stage (E2E-01)"
  - "tests/test_observability.py: log-shape and redaction assertions over the same run (OBS-02)"
  - "tests/fakes.py: FakeAgentIDE.worktree_root and FakeAgentIDE.clock, thread_state(worktree_root=, last_activity=)"
  - "task transition, stage dispatched, dispatch decision and the stage executors' log lines carry stage, attempt, run_id and thread_id as the contract requires"
affects: [03-14, 03-15]
actuals:
  tokens: 8700
  tasks: 2
  commits: 3
tech-stack:
  added: []
  patterns:
    - "Scene: a test rig that drives the real CLI (tick, report, approve, reject) against fakes at the T3, code-host and source-control seams only"
    - "log contract checked by deriving the open lease from the log itself (dispatch transition opens it, run-end transition closes it)"
key-files:
  created:
    - tests/test_e2e_pipeline.py
    - tests/test_observability.py
  modified:
    - tests/fakes.py
    - src/code_factory/tick.py
    - src/code_factory/stages/agent.py
    - src/code_factory/stages/command.py
    - src/code_factory/stages/rebase.py
    - src/code_factory/stages/publish_pr.py
key-decisions:
  - "A tick step settles runner-owned stages (rebase, command, publish) before the replay check: their poll finishes on the next tick by design, so the repeat-tick no-op check runs when the task rests on an agent run or a gate"
  - "thread_id on a transition line is the run's verifier session thread when there is one, else the task thread"
  - "The secret scan skips the operator's own brief.md: the store keeps the brief verbatim, only rendered prompts are redacted"
requirements-completed: [E2E-01, OBS-02, TICK-04, STAGE-01, STAGE-02, STAGE-03, STAGE-04]
duration: 45min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 13: End-to-end run and structured-log contract Summary

**One scripted test now carries a task through the shipped default pipeline (discuss, plan, implement, rebase, verify_cmd, verify_review on a second model, review) to a draft PR using the real store, CLI, `report` command and command executor; the same run proves every tick and stage log line carries its stage, attempt, run, thread and cost and none carries a prompt, report, output or secret.**

## What was built

- **Scripted run (Task 1).** `Scene` wraps the real CLI. `drive` ticks a bounded number of times until a predicate holds; `agent_turn` writes a report file inside the run's worktree, submits it through `report` with the worktree as cwd, records a priced token usage and finishes the fake thread. Default config uses `verify_command: "true"`, `t3` and a different-model `verifier:`, and prices for both models. Tests: draft PR at the review gate with body equal to review.md and the seven expected dispatches in the journal; spec and plan yaml in the implement message, verify_log in the verify_review message and under the proof heading of review.md; `reject --notes FIX-THE-NAMING` shows up under the feedback heading of the next implement message, the PR is reused, a merged PR ends the task `done` with `clean_up` called for the task worktree and branch; an override pipeline advances an auto gate at ambiguity 0.1, waits at 0.5, and a `gate: none` stage needs no operator; every tick is repeated and journal lines match the tick log one to one.
- **Log contract (Task 2).** The run is reused with a container secret in the environment, a brief carrying the secret and a marker, a report marker and a verify-output marker. Assertions: stage and attempt on every task line, run_id on every line between a dispatch and its run end, thread_id on agent dispatch and finish lines (the verifier's own thread on `verify_review`), `cost_usd` as a float on the seven run ends and positive in total, no secret or marker in any record, and the secret absent from every store file except the operator's `brief.md`.
- **Log fixes the assertions forced (commit `9fe65d9`).** `attempt` joined the shared extras of tick and the four executors; `task transition` gained `stage` and `thread_id`; `stage dispatched` resolves the verifier session's thread; `dispatch decision` carries the lease of a run in flight; PR-state, cleanup and budget lines gained `stage` and `attempt`. No new LOG_FIELDS keys; `cli.py` untouched.

## Task Commits

1. **Task 1: scripted end-to-end run** - `e803b84`
2. **Task 2: log fixes** - `9fe65d9`, then **assertions** - `d3113ab`

## Verification

`make verify`: `1514 passed, 4 deselected` (ruff lint and format, mypy strict, import-linter, marker scan clean). `tests/test_e2e_pipeline.py` 6 tests in about 11 s, `tests/test_observability.py` 6 tests in about 13 s.

## Deviations from Plan

### Process

**1. RED commit not made.** The plan asks for a RED commit with `--no-verify`; this run forbids `--no-verify` and pre-commit runs `make verify` (same as 03-05..03-12). The failing log assertions were observed locally (33 lines without `stage`, lease and thread gaps), then the src fix was committed first (existing tests stay green) and the assertions second. Executed on the main tree, not in a worktree (orchestrator instruction).

### Interpretation

**2. Replay check scope (edge E2E-01).** "Tick twice changes nothing" is false at the step right after a rebase, command or publish start: those runner-owned stages finish on the next poll by design (03-06, 03-09). `Scene.tick` therefore settles them (rebase and publish with an assert that polling re-runs no rebase, push, PR or send; the command by waiting for its exit file, which keeps the test race-free) and then repeats the tick at rest on an agent run or a gate, asserting an identical store, zero new send, start, PR, push, rebase or cleanup, and journal lines matching the tick's `task transition` lines one to one with unique lease keys.

**3. Secret scan excludes brief.md.** The plan's `assert_secret_absent(..., root=store)` would fail on `brief.md`, which the store keeps verbatim from the operator (only rendered prompts and PR bodies are redacted). The test asserts the secret is in brief.md (control), absent from every other store file and from every record, and `***` in the rendered discuss prompt.

**4. Helper signatures.** `drive` and `agent_turn` take a `Scene` instead of `(store, collaborators)` and `(ide, task)`: both need the CLI capture fixture and the tasks dir. The fake IDE options default to `None` (falling back to the module `FAKE_WORKTREES_ROOT` and `FAKE_NOW` at call time) instead of the constant values, because `test_tick_tracer` monkeypatches those module globals and a default bound at definition time broke it.

### Auto-fixed Issues

**5. [Rule 2 - Missing critical functionality] Log lines missing correlation fields.** Found by Task 2 assertions (T-03-13-02). Fix and files above, commit `9fe65d9`.

## Known Stubs

None.

## Threat Flags

None. T-03-13-01 and T-03-13-02 are covered by the new assertions.

## Debt

No new item filed. Related existing item: `docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md` (`agent_run` lines have no task id, so they sit outside this contract). Not covered by the run and left as is: `task unreadable` has no task record, so no stage or attempt.

## Notes for later plans

- 03-14: document the `verifier:` block, since the default pipeline cannot start `verify_review` without it.
- The e2e rig takes about 11 s per file; it is pure Python and real `sh`, no network.

## Self-Check: PASSED

Files tests/test_e2e_pipeline.py and tests/test_observability.py present; commits e803b84, 9fe65d9 and d3113ab exist.
