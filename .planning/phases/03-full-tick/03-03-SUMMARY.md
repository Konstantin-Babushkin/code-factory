---
phase: 03-full-tick
plan: 03
subsystem: agent-executor
tags: [agent-executor, replay-safety, nudge, questions, t3, python-3.14]
requires:
  - phase: 03-full-tick
    provides: AgentExecutor tracer, StageContext, RunLease, Tick (plan 03-01)
provides:
  - "stages/agent_run.py: TurnState, read_baseline, send_turn, adopt_latest_run, turn_state, thread_facts, read_report, nudge_message, question_report"
  - "AgentExecutor.prepare/start/poll: find before start, ThreadBranchTaken adoption, adopt-or-send by baseline, nudge once, questions, failed and vanished threads"
  - "StageReport.questions and report_command(task_id, stage)"
  - "FakeAgentIDE.latest_runs and finish"
  - "t3: project add timeout is AgentIDEUnavailable"
affects: [03-06, 03-09, 03-11]
actuals:
  tokens: 21000
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "poll decides one TurnState with a pure function, then performs the single side effect of that branch (only the first nudge sends)"
    - "the executor returns a lease value; tick is still the only writer of task state"
key-files:
  created:
    - src/code_factory/stages/agent_run.py
    - tests/test_stage_agent.py
    - docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md
  modified:
    - src/code_factory/stages/agent.py
    - src/code_factory/reports.py
    - src/code_factory/clients/t3.py
    - tests/fakes.py
    - tests/test_reports.py
    - tests/test_t3_client.py
    - tests/test_tick_tracer.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "TurnState.FAILED has the value run_failed, not failed: the status-name AST guard rejects the literal failed in stages/ (TurnState is not exempt like ThreadStatus)"
  - "A waiting thread finishes with the agent's own question only when the report outcome is questions; any other report is ignored there and the thread question is used"
  - "Poll adopts the latest run when the lease has none, but never the baseline run (that run is not ours)"
requirements-completed: [TICK-03, TICK-05, TICK-06, STAGE-01, STAGE-02]
coverage:
  - id: D1
    description: "agent start never makes a second thread or run for the same lease"
    requirement: TICK-06
    verification:
      - kind: unit
        ref: "tests/test_stage_agent.py -k start (find, ThreadBranchTaken, baseline adopt-or-send, lease with run)"
        status: pass
    human_judgment: false
  - id: D2
    description: "poll maps thread state to one typed result; one nudge before a missing report fails"
    requirement: TICK-03
    verification:
      - kind: unit
        ref: "tests/test_stage_agent.py -k poll (16 tests)"
        status: pass
      - kind: integration
        ref: "tests/test_tick_tracer.py::test_tick_nudges_an_idle_thread_without_a_report_once_and_records_it_on_the_lease"
        status: pass
    human_judgment: false
  - id: D3
    description: "questions travel on every report and a waiting thread becomes outcome questions"
    requirement: STAGE-02
    verification:
      - kind: unit
        ref: "tests/test_reports.py::test_every_report_model_accepts_questions"
        status: pass
      - kind: unit
        ref: "tests/test_stage_agent.py::test_poll_waiting_thread_without_a_report_asks_the_thread_question"
        status: pass
    human_judgment: false
  - id: D4
    description: "project add timeout is retryable, thread start and send stay outcome unknown"
    requirement: TICK-05
    verification:
      - kind: integration
        ref: "tests/test_t3_client.py::test_a_timeout_on_project_add_is_unavailable_because_it_is_safe_to_repeat"
        status: pass
    human_judgment: false
duration: 30min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 03: Agent Executor Summary

**The agent executor now starts replay-safely (find before start, adopt a taken branch, adopt-or-send by baseline run) and maps every thread state to one typed poll result, with one nudge before a missing report fails and questions carried from the report or the thread.**

## Accomplishments

- D-01: start with no task thread calls `find_thread` first, adopts a found thread and its latest run, adopts the thread of `ThreadBranchTaken`, and only then calls `start_thread`. With a thread it compares `show().latest_run_id` with the lease baseline: changed means adopt, unchanged means send; a lease that already has `agent_run_id` makes no IDE write. `AgentIDEOutcomeUnknown` and `AgentIDEUnavailable` propagate unchanged.
- D-07: poll runs `turn_state` and acts once: busy or not-started gives `Running` with the thread heartbeat, idle with a valid report gives `Finished`, idle without a report sends one nudge ending in `report_command(...)` and records `nudged` plus the nudge run id on the lease, idle again without a report gives `RunError("no report after nudge")`.
- D-06: a waiting thread finishes with `outcome questions`, using the report's own `questions` or `last_message` plus the thread link. `StageReport.questions` sits on the base so every artifact model inherits it.
- Failed thread gives `RunError("agent run failed")`; vanished thread gives `RunError("thread not found")`; an older idle run is never read as ours (T-03-03-02).
- `agent_run.py` holds the primitives so the rebase executor (03-06) reuses them.
- t3: `project add` left `MUTATING_OPERATIONS`; its timeout is a plain `AgentIDEUnavailable`.

## Task Commits

1. **Task 1: report questions, report command, fake turn helpers, t3 classification** - `447c35c` (feat)
2. **Task 2: replay-safe start** - `64cfc23` (feat)
3. **Task 3: poll mapping** - `3c2b740` (feat)

## Verification

`make verify`: `1160 passed, 4 deselected` (ruff, mypy strict, import-linter 9 kept, marker scan clean). `-k start`: 14 tests pass; `-k poll`: 16 pass.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits not made separately**
- **Issue:** the plan's red policy asks for `git commit --no-verify` RED commits; the orchestrator forbids `--no-verify` and the hook runs `make verify`.
- **Fix:** tests were written first and observed failing (AttributeError on `finish`; 4 then 11 failing executor tests), then committed with the implementation in one `feat` commit per task. Same handling as 03-01 and 03-02.

**2. [Rule 1 - Bug avoided] `TurnState.FAILED` value is `run_failed`**
- **Found during:** Task 3 design
- **Issue:** the interfaces block lists `FAILED = "failed"`, but the same block requires member values not to equal a task status name, and the AST guard (`tests/test_architecture.py`) flags the literal `failed` in `stages/`.
- **Fix:** value `run_failed`. Nothing outside the enum reads the value.
- **Files modified:** src/code_factory/stages/agent_run.py

**3. [Rule 1 - Bug] Existing tracer test contradicted the nudge rule**
- **Issue:** `test_tick_leaves_the_task_alone_until_the_run_and_the_report_agree[no report yet]` asserted a byte-identical task dir for an idle finished run with no report; D-07 now requires one nudge there.
- **Fix:** kept the `older run id` row as its own test and replaced the other with a test asserting one nudge recorded on the lease.
- **Files modified:** tests/test_tick_tracer.py

**4. [Rule 2 - Missing critical] Poll adoption guard and extra helpers**
- `adopt_latest_run` refuses to adopt the baseline run as ours (a lease whose send never happened would otherwise take the previous turn's result), and `question_report` fills a reported `questions` outcome that has no text. Both are additive to the planned interface and covered by tests.

**5. Logging detail**
- `send_turn` has no task id in its signature, so its `run adopted` and `turn sent` lines carry the lease key, thread id and agent run id only. Filed as debt (below).

## Debt

- Filed `docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md` (nice).
- `2026-11-09-t3-outcome-unknown-has-no-consumer` stays active: this plan drops `project add` from the mutating set; the consumer and the debt closure are plan 03-09.

## Known Stubs

None. `AgentExecutor.cancel` still only logs `agent ide has no interrupt` (t3 0.1.7 has no interrupt command; plan-defined).

## TDD Gate Compliance

RED was observed but not committed separately (orchestrator forbids `--no-verify`; the hook runs `make verify`). Git history has three `feat(03-03)` commits and no `test(03-03)` commit. WARNING per gate rules: RED gate commit missing for all three tasks.

## Threat Flags

None. T-03-03-01 (invalid report re-validated on every read, nudged then failed), -02 (run id must match), -03 (find before start, branch-taken adoption, baseline compare) and -04 (constant texts, no prompt or report content in logs) are mitigated and table-tested.

## Self-Check: PASSED

- Files: src/code_factory/stages/agent_run.py, tests/test_stage_agent.py, docs/tech_debt/active/2026-11-09-agent-run-logs-lack-task-id.md found.
- Commits: 447c35c, 64cfc23, 3c2b740 found in git log.
- `make verify` passed before each commit (pre-commit hook), final 1160 tests.
