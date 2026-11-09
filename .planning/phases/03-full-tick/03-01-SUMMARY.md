---
phase: 03-full-tick
plan: 01
subsystem: tick
tags: [tick, run-lease, stage-registry, report-command, import-linter, python-3.14]
requires:
  - phase: 02-clients
    provides: AgentIDE port and T3 client, GitClient, CodeHost port, fakes (FakeAgentIDE, FakeCodeHost)
  - phase: 01-lifecycle-rewrite
    provides: pure lifecycle.transition, decide_dispatches, pinned pipelines, task store
provides:
  - "tick.Tick(store, collaborators, now).run() dispatching a queued agent stage through the stage registry"
  - "RunLease full D-01 shape (lease intent saved before the IDE call) and RunFacts"
  - "lifecycle run_key, next_run_id, has_run_in_flight, stage_spec; events RunProgress and StageDone.run_id"
  - "code-factory report command (validates against the stage model, writes report.json, no lock, never touches task.yaml)"
  - "stages/registry (StageContext, StageExecutor, results, StageSetupError, build_executors) and stages/agent (AgentExecutor)"
  - "render.py prompt rendering, TaskStore run-dir helpers, SourceControl port, Collaborators seam, FakeSourceControl"
  - "import-linter contracts fencing stages and tick; LOG_FIELDS holds every key the phase logs"
affects: [03-02, 03-03, 03-06, 03-08, 03-09, 03-11, 03-12]
actuals:
  tokens: 18300
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns:
    - "intent-first dispatch: Dispatch + journal line saved under the tick lock, then the IDE call, then RunProgress with the facts (save_task, no journal)"
    - "executors return typed results (Started, Running, Finished, RunError) and never write state; tick applies every event through lifecycle.transition"
    - "save only when the transition changed the task, so an idle tick leaves the task dir byte-identical"
key-files:
  created:
    - src/code_factory/tick.py
    - src/code_factory/render.py
    - src/code_factory/stages/__init__.py
    - src/code_factory/stages/registry.py
    - src/code_factory/stages/agent.py
    - tests/test_tick_tracer.py
    - tests/test_render.py
    - docs/tech_debt/active/2026-11-09-run-dir-created-before-stage-setup-check.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/lifecycle.py
    - src/code_factory/reports.py
    - src/code_factory/task_store.py
    - src/code_factory/ports.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/fakes.py
    - tests/factories.py
    - tests/test_lifecycle.py
    - tests/test_models.py
    - tests/test_show_and_tick.py
    - tests/test_task_store.py
    - tests/test_fakes.py
    - tests/test_architecture.py
key-decisions:
  - "Lease key is <stage>:<attempt> with attempt task-wide (next_run_id = stage:attempt+1), so every dispatch gets a unique id; Dispatch rejects any other key"
  - "AgentExecutor.start reads show() after start_thread/send to seed heartbeat_at and worktree, so the first poll changes nothing and a second tick is byte-identical (TICK-06)"
  - "Finished facts are applied with RunProgress before StageDone, because StageDone clears the lease and would drop them"
  - "build_executors imports AgentExecutor inside the function: agent.py imports the registry types, so a top-level import would be circular"
  - "render_stage_message substitutes only the stage's consumed artifacts; a missing input becomes StageSetupError in tick and the task is skipped without state change"
patterns-established:
  - "Tick logs constant messages with LOG_FIELDS extras only; prompt and report text are never logged"
  - "fake_collaborators() in tests/factories.py is the only way run_cli reaches a collaborator, so no test touches a real client"
requirements-completed: [TICK-05, TICK-06, REPORT-01, STAGE-01, ARCH-02, OBS-02]
coverage:
  - id: D1
    description: "tick dispatches a queued agent stage, saving the lease intent before the IDE call and the facts after"
    requirement: TICK-05
    verification:
      - kind: e2e
        ref: "tests/test_tick_tracer.py::test_tick_saves_the_lease_and_facts_of_a_dispatched_agent_stage"
        status: pass
      - kind: e2e
        ref: "tests/test_tick_tracer.py::test_ide_failure_on_start_keeps_the_intent_and_exactly_one_dispatch_line"
        status: pass
    human_judgment: false
  - id: D2
    description: "code-factory report validates and writes report.json without the lock or any task.yaml change"
    requirement: REPORT-01
    verification:
      - kind: e2e
        ref: "tests/test_tick_tracer.py::test_report_validates_and_writes_only_the_run_report"
        status: pass
      - kind: e2e
        ref: "tests/test_tick_tracer.py::test_report_does_not_take_the_tick_lock"
        status: pass
    human_judgment: false
  - id: D3
    description: "next tick applies StageDone(run_id) and the discuss human gate leaves the task waiting"
    requirement: STAGE-01
    verification:
      - kind: e2e
        ref: "tests/test_tick_tracer.py::test_tick_applies_the_report_and_the_human_gate_leaves_the_task_waiting"
        status: pass
    human_judgment: false
  - id: D4
    description: "second tick and locked tick change nothing"
    requirement: TICK-06
    verification:
      - kind: integration
        ref: "tests/test_tick_tracer.py::test_a_second_tick_with_nothing_new_dispatches_and_writes_nothing"
        status: pass
      - kind: integration
        ref: "tests/test_tick_tracer.py::test_a_tick_while_the_lock_is_held_does_nothing"
        status: pass
    human_judgment: false
  - id: D5
    description: "import contracts fence stages and tick; log allowlist holds the phase keys"
    requirement: ARCH-02
    verification:
      - kind: other
        ref: "uv run lint-imports (8 kept)"
        status: pass
      - kind: unit
        ref: "tests/test_tick_tracer.py::test_log_formatter_keeps_every_key_the_phase_logs_and_drops_the_rest"
        status: pass
    human_judgment: false
duration: 35min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 01: Tick Tracer Summary

**`code-factory tick` now dispatches a queued agent stage through a stage registry and agent executor to a fake T3 IDE with the lease intent journaled before the IDE call; `code-factory report` hands the artifact back and the next tick applies `StageDone(run_id)` into the human gate.**

## Performance

- **Duration:** about 35 min
- **Completed:** 2026-11-09
- **Tasks:** 2
- **Files modified:** 25 (8 created)

## Accomplishments

- Tracer path works end to end through the real CLI: queued -> running (lease `discuss:1`, run dir `01-discuss`, prompt saved) -> reported -> waiting at the discuss gate with no lease.
- Crash window of D-01 closed on the write side: when the IDE raises on `start_thread`, task.yaml holds the running lease with `sent_at` null and the journal holds exactly one dispatch line.
- `RunLease` shape is final for the phase (`rounds`, `nudged`, `baseline_run_id`, `agent_run_id`, `heartbeat_at`, `run_dir`); 03-12 adds one defaulted field.
- Lifecycle stays pure: `Dispatch` checks the lease key, `StageDone` and the new `RunProgress` check the run id, replayed or late events raise `IllegalTransitionError`.
- Composition seam: `Collaborators(ide, code_host_for, source_control, environ)`, `default_collaborators(environ)`, `main(..., collaborators=)`, `SourceControl` port with `FakeSourceControl`.
- Import contracts: 8 kept (stages cannot import store, lifecycle, tick, cli, operations, pipeline, render or any client; tick cannot import clients, cli, operations). `LOG_FIELDS` carries all eleven keys later plans log.

## Task Commits

1. **Task 1: tick dispatches discuss, the agent reports, tick applies StageDone** - `dfe38dd` (feat)
2. **Task 2: composition seam, import contracts and log keys** - `22565d5` (feat)

## Verification

`make verify`: `942 passed, 4 deselected in 35.69s` (ruff, mypy strict, import-linter 8 kept, marker scan all clean).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits not made separately**
- **Found during:** Task 1 and Task 2 (commit protocol)
- **Issue:** the plan's red policy asks for `git commit --no-verify` RED commits; the orchestrator instruction for this run forbids `--no-verify`, and the pre-commit hook runs `make verify`, which a commit with failing tests cannot pass.
- **Fix:** wrote the tests first and watched them fail (ImportError on `code_factory.tick`, then on `SourceControlError`), then committed tests and implementation together in one `feat` commit per task.
- **Impact:** the plan acceptance line "git log shows `test(03-01): add failing tick tracer tests` before the feat commit" is not met. See TDD Gate Compliance.

**2. [Rule 1 - Bug avoided] AgentExecutor.start seeds heartbeat and worktree**
- **Found during:** Task 1 design (plan behavior "idle poll leaves task dir byte-identical")
- **Issue:** with the plan's thin poll (`heartbeat_at = last_activity`), the first poll after dispatch always rewrote task.yaml, contradicting TICK-06 and the second-tick test.
- **Fix:** `start` calls `ide.show(thread_id)` once after `start_thread`/`send` and stores `heartbeat_at` and `worktree`; later polls change nothing while the thread is unchanged.

**3. [Rule 3 - Blocking] build_executors imports AgentExecutor locally**
- **Issue:** registry.py owns the types and `build_executors` (plan), agent.py imports those types; a top-level import is circular.
- **Fix:** function-local import with a one-line why comment. Module paths stay as the plan fixed them.

**4. [Rule 2 - Missing critical] Store and render unit tests; fake tests**
- Added tests/test_render.py, run-dir/save_task/read_brief tests in tests/test_task_store.py and FakeSourceControl tests in tests/test_fakes.py (not listed in the plan's file list) so new public boundaries are covered directly.

**5. `fake_collaborators` lives in tests/factories.py from Task 1**
- Plan allowed it in the test file for Task 1 and moving it in Task 2. `run_cli` needs it for every call (so no test builds a real T3 client), so it went into factories at once and Task 2 only extended it.

## Debt

- Filed `docs/tech_debt/active/2026-11-09-run-dir-created-before-stage-setup-check.md` (nice): a `StageSetupError` leaves an empty run dir per tick.
- `2026-11-09-stage-events-carry-no-run-id` stays active: `StageDone` carries `run_id` now, `RunFailed` still does not (plan 03-09).
- A lease whose IDE call crashed (`sent_at` null, no thread) is not yet reconciled: poll returns `Running` with no change. Crash adoption is plan 03-03.

## Known Stubs

None. `AgentExecutor.cancel` only logs `agent ide has no interrupt` because t3 0.1.7 has no interrupt command (plan-defined behavior, not a placeholder).

## TDD Gate Compliance

RED was observed (collection ImportError before each implementation) but not committed separately: the orchestrator forbids `--no-verify` and the hook runs `make verify`. Git history has two `feat(03-01)` commits and no `test(03-01)` commit. WARNING per gate rules: RED gate commit missing.

## Threat Flags

None. `report` is the only new input boundary and it is the planned T-03-01-01/02 surface: JSON validated by the stage model, writes only into the live lease's run dir, never `task.yaml`, no lock.

## Self-Check: PASSED

- Files: src/code_factory/tick.py, render.py, stages/{__init__,registry,agent}.py, tests/test_tick_tracer.py, tests/test_render.py found.
- Commits: dfe38dd, 22565d5 found in git log.
- `make verify` passed before each commit (pre-commit hook) with 942 tests.
