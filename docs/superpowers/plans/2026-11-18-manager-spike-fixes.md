# Manager Spike Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix what the live spike on a throwaway repo found in the manager agent, so autonomous mode works end to end and the operator keeps control of it.

**Architecture:** No new modules. Prompt rendering learns whether a human is asking (`render.py`, `tick.py`); the manager job honors the operator's STOP, usage pause and day budget (`manager_run.py`); the desk prompt carries explicit paths and soul state; the decision log learns when a shadow decision can no longer get a human outcome.

**Tech Stack:** Python 3.14, uv, pydantic, pytest, existing `FakeAgentIDE` and `tests/tick_harness.py`.

**Spec:** `docs/superpowers/specs/2026-11-18-manager-agent-design.md`, L49 in `docs/architecture/decision_log.md`. The spike evidence is the controller's report (3 live items PASS; item 4 partial; defects D1-D8), summarised per task below.

## Global Constraints

- Gate: `make verify` (ruff, format, mypy strict, import-linter, markers, pytest, tech-debt labels). State the command and the result line. The commit hook reruns it (about 8 minutes): run it once yourself, then commit, with a 600000 ms timeout.
- No `Any`, no `dict[str, Any]`, no docstrings or comments except a non-obvious why. Positive boolean names. No stage-id or status string literals in src outside `status.py`/`lifecycle.py`.
- The runner/Operations stay the only writers of task state. Never log prompt text, spec text, verdict reasons or answers.
- Pure rules stay in `manager.py`; I/O in `manager_run.py`/`manager_store.py`; vendor shapes stop at `clients/`.
- Mode is read live from `config.manager.mode`; the gate kind stays pinned (`GateMode.HUMAN`).
- Commits: Conventional Commits, normal prose, each ending with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- When a task fixes a debt item in `docs/tech_debt/active/`, set `Status: resolved`, add the commit sha, and `git mv` it into `docs/tech_debt/resolved/` in the same commit (AGENTS.md).

## Review Focus

- `yolo: true` without `manager`, and `mode: shadow`: the gated stage prompt is byte-identical to today (still asks the human with buttons). Task 1.
- `code-factory stop` must stop the manager job entirely: no thread started, nothing applied, nothing polled. Task 2.
- A usage pause or an exhausted day budget must stop NEW manager threads but still let an already written verdict be applied or recorded. Task 2.
- The desk must be able to run every command it is told to run from its own worktree with no environment variables. Task 3.
- A hold, resume then approve sequence still gets its human outcome recorded; a cancelled task's decision stops counting as undecided. Task 4.

---

### Task 1: Autonomous gates do not ask the human (D1, high)

Spike evidence: in autonomous flow the manager approves by `Operations.approve`, never by the T3 button. The discuss agent had asked "Approve discuss?" (AskUserQuestion, from `gate_contract`), so that request stayed pending; the next stage's message was `delivery: queued` behind it, and `turn_state` read it as `questions` (the stage went to `blocked` with the whole discuss prompt as its question). This would hit every gate in autonomous mode.

**Files:**
- Modify: `src/code_factory/manager.py` (`is_autonomous`), `src/code_factory/render.py` (`gate_contract`, `render_stage_message`), `src/code_factory/tick.py` (`_render_agent_message` and its call site)
- Test: `tests/test_render.py`, `tests/test_manager.py`, `tests/test_tick_e2e.py` or a new `tests/test_tick_manager_prompt.py` (follow `tests/tick_harness.py`)

**Interfaces:**
- Produces: `manager.is_autonomous(config: FactoryConfig) -> bool` (true only when `config.manager` is set and its mode is `ManagerMode.AUTONOMOUS`).
- Produces: `gate_contract(task_id, stage, note, asks_human: bool = True) -> str` and `render_stage_message(stage, template, inputs, gate_note="", asks_human: bool = True) -> str`. With `asks_human=False` the contract keeps the "Gate note" paragraph (the report command still refuses an ok report without `gate_note`) and replaces the whole "After you report" section with a short one: the task goes to the manager next; ask nobody, post nothing as a question, end your turn once the report command succeeds. `asks_human=True` output is byte-identical to today.
- `tick._render_agent_message` passes `asks_human=not manager.is_autonomous(config)`; find how it can reach the live config (the dispatch path already has it).

- [ ] **Step 1: Write failing tests:** `test_gate_contract_defaults_to_asking_the_human` (equal to the pre-change text, assert on a stored literal fragment containing `AskUserQuestion`); `test_gate_contract_for_the_manager_keeps_the_note_and_drops_the_question` (no `AskUserQuestion`, no `Approve`/`Reject` button labels, still names `gate_note` and the report command); `test_is_autonomous_table` (no manager, shadow, autonomous); `test_dispatching_a_gated_stage_in_autonomous_mode_sends_no_button_question` and `test_dispatching_a_gated_stage_in_shadow_mode_still_asks_with_buttons` (through the tick rig: inspect `rig.ide.sent` / started message).
- [ ] **Step 2: Run** `uv run pytest tests/test_render.py tests/test_manager.py -q` plus the new tick test file. Expected: FAIL.
- [ ] **Step 3: Implement** the three signatures and the wiring; one function decides (`is_autonomous`), render only formats.
- [ ] **Step 4: Run** the same tests. Expected: PASS. Then `make verify`.
- [ ] **Step 5: Commit** `fix(manager): autonomous gates stop asking the human with buttons`.

### Task 2: The manager honors STOP, usage pause and day budget (D4)

Spike evidence: `manager_run.py` has no `is_stopped`, usage-pause or budget code, so `code-factory stop` ("tick does nothing until start") does not stop an autonomous manager that spends model tokens and approves gates. Manager sessions are not in the per-task cost (stats showed only the discuss run); the day spend read by tick (`usage_since`, all Claude transcripts since midnight) very likely includes them; the per-task `cost_usd` excludes them by design (documented in Task 5, not changed).

**Files:**
- Modify: `src/code_factory/manager_run.py` (`ManagerRunner.advance`), `src/code_factory/manager.py` (pure decision), `src/code_factory/cli.py` only if collaborators need wiring
- Test: `tests/test_manager_run.py`, `tests/test_manager.py`

**Interfaces:**
- Produces in `manager.py`: `class Hold(StrEnum)`: `NONE`, `STOPPED`, `NEW_RUNS_PAUSED` and a pure `hold_for(is_stopped: bool, is_usage_paused: bool, is_day_over_budget: bool) -> Hold` (stopped wins; pause or budget gives `NEW_RUNS_PAUSED`).
- `advance` computes the three inputs from the store (`store.is_stopped()`, `usage_pause.active_pause_until(store, config.usage_limit.pause_minutes, now)`, `store.read_day_spend()` only when its `day` is today's UTC day, then `health.is_over_day_budget`) and: `STOPPED` returns an empty `ManagerReport` after one info log with the reason, doing nothing at all; `NEW_RUNS_PAUSED` runs the sweep and settles/applies existing runs but starts no new thread (log the skip once per run with the reason).

- [ ] **Step 1: Write failing tests:** table test of `hold_for`; runner: `test_stop_present_starts_polls_and_applies_nothing`; `test_usage_pause_starts_no_new_thread_but_applies_a_written_verdict`; `test_exhausted_day_budget_starts_no_new_thread`; `test_stale_day_spend_from_yesterday_does_not_hold`; `test_clearing_stop_resumes_the_manager`.
- [ ] **Step 2: Run** `uv run pytest tests/test_manager.py tests/test_manager_run.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** as above; keep `advance` readable (decide hold first, then act).
- [ ] **Step 4: Run** the same tests; then `make verify`.
- [ ] **Step 5: Commit** `fix(manager): honor stop, usage pause and the day budget`.

### Task 3: Desk prompt carries explicit paths and soul state; manager thread titles tell sessions apart (D3, D8)

Spike evidence: the desk thread has no `CODE_FACTORY_*` environment and the prompt's commands carry no `--tasks-dir`; it said "CODE_FACTORY_CUSTOMIZATIONS_DIR unset", could not read the global soul, and started the soul interview although a soul existed. Both manager session threads were titled `0001 manager session · <task title>`.

**Files:**
- Modify: `src/code_factory/render.py` (`desk_prompt`), `src/code_factory/prompts/desk.md`, `src/code_factory/manager_desk.py`, `src/code_factory/manager_run.py` (session title), `src/code_factory/manager_store.py` only if a path accessor is missing
- Test: `tests/test_render.py`, `tests/test_manager_desk.py`, `tests/test_manager_run.py`

**Interfaces:**
- `desk_prompt(template, tasks_dir, soul_path, soul_starter, global_soul_path: Path | None, has_global_soul: bool) -> str`: every `code-factory` command line in `desk.md` is written `code-factory --tasks-dir <tasks_dir> ...` (the global flag exists on the parser), the prompt names the absolute global soul path (or says the customizations directory is not configured), and one of two sentences states the state: a global soul exists and the desk should read it and offer to refine it, or none exists and the desk should run the interview from the starter. `ensure_desk_thread` computes `has_global_soul` from the store (no exception: a missing file is data here).
- Manager session thread title: `session_title(task_id, f"{MANAGER_LABEL} {stage} {kind}", task_title)` so the discuss and plan decisions of one task have different titles; keep the title starting with the task number.

- [ ] **Step 1: Write failing tests:** `test_desk_prompt_commands_carry_tasks_dir` (every line starting with `code-factory ` in the rendered prompt contains `--tasks-dir`); `test_desk_prompt_names_the_global_soul_path_and_says_it_exists`; `test_desk_prompt_says_no_global_soul_and_starts_the_interview`; `test_desk_prompt_without_a_customizations_dir_says_so`; `test_manager_threads_for_two_stages_of_one_task_have_different_titles`.
- [ ] **Step 2: Run** the focused tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same tests; then `make verify`.
- [ ] **Step 5: Commit** `fix(manager): give the desk explicit paths and tell manager sessions apart`.

### Task 4: Decisions close when no human outcome can come; three must-debts (D2 plus debt)

Spike evidence: after `cancel`, the escalated decision stayed counted as "undecided" forever. Same family as debt `2026-11-18-manager-shadow-outcomes-never-closed.md` (outcome read only at `journal[journal_len]`, so hold/resume loses it; questions/needs_human, held and cancelled gates are rescanned forever). Also fix the two other `must` manager debts: `2026-11-18-manager-soul-file-read-crashes-the-job.md` and `2026-11-18-manager-corrupt-start-file-loops-without-bound.md`.

**Files:**
- Modify: `src/code_factory/manager.py` (`ClosedRecord`, `human_outcome` search, `agreement_report`), `src/code_factory/manager_run.py` (`_record_human_outcomes`, `_start_failed`), `src/code_factory/manager_store.py` (soul readers), `src/code_factory/render.py` (`agreement_text`), `src/code_factory/cli.py` (`manager run` prints the typed soul error)
- Test: `tests/test_manager.py`, `tests/test_manager_run.py`, `tests/test_manager_store.py`, `tests/test_render.py`, `tests/test_cli.py`
- Move: the three debt files above into `docs/tech_debt/resolved/` in the fixing commit.

**Interfaces:**
- `ClosedRecord(FrozenModel)`: `kind: Literal["closed"]`, `decision_id: str`, `reason: str`, `at: AwareDatetime`; added to the `ManagerRecord` union.
- Human outcome rule (pure, table-tested): the FIRST journal entry at index >= `journal_len` whose `event` is approve or reject is the human outcome (approve or reject); otherwise, when the task is finished (done or cancelled) or its directory is gone, the decision is closed (reason names which); otherwise it stays undecided (hold and resume do not close it).
- `agreement_report` gains `closed: int` and no longer counts closed decisions as undecided; `agreement_text` adds `closed: N decisions whose task ended without a human approve or reject`.
- `ManagerStore.read_global_soul`/`read_project_soul` convert `UnicodeDecodeError`/`OSError` into the typed store error with the path (`manager run` prints it and exits nonzero, like the missing-soul case).
- A corrupt or unreadable `start.json` counts as exhausted: a forced ESCALATE decision naming the file, then the task moves on (no infinite per-run exception).

- [ ] **Step 1: Write failing tests:** table for the outcome rule (hold, resume, approve → approve recorded; cancel → closed; done → closed; still waiting → undecided; question or needs_human shadow decisions with a later answer entry → undecided until finished); `test_closed_decision_is_not_rescanned_or_counted_undecided`; `test_agreement_text_shows_closed_line`; `test_non_utf8_global_soul_raises_the_typed_error_naming_the_path`; `test_manager_run_prints_the_typed_soul_error_and_exits_nonzero`; `test_corrupt_start_file_escalates_instead_of_looping`.
- [ ] **Step 2: Run** the focused tests. Expected: FAIL.
- [ ] **Step 3: Implement**; resolve the three debt files in the same commit.
- [ ] **Step 4: Run** the same tests; then `make verify`.
- [ ] **Step 5: Commit** `fix(manager): close decisions that cannot get a human outcome and type the soul read errors`.

### Task 5: Docs and the remaining findings as debt (D5, D6, D7)

**Files:**
- Modify: `docs/architecture/decision_log.md` (L49), `docs/architecture/workflow.md` (the manager diagram only if its text now lies), `docs/HOW_TO_DEVELOP.md` (Russian)
- Create: `docs/tech_debt/active/2026-11-18-spike-environment-and-noise.md` (Severity: nice, Effort: low) and `docs/tech_debt/active/2026-11-18-cancel-leaves-task-worktree-and-thread.md` (Severity: must, Effort: low)

- [ ] **Step 1: L49 and HOW_TO_DEVELOP:** the live checklist records the spike result with the date: desk creation, desk access (only with a `code-factory` wrapper that sets the environment, now unnecessary for the desk since its commands carry `--tasks-dir`; decision threads still need `code-factory` on the agent PATH and `CODE_FACTORY_TASKS_DIR`), and a shadow decision with the spec text in its prompt all PASSED on a throwaway repo against the real T3 desktop app; the daemon started all three jobs and stopped cleanly; the read-only customizations mount and a second `manager desk` call are still UNVERIFIED. State the new behavior: in autonomous mode the gated agent stage is not told to ask with buttons (a task escalated by the manager is resolved by the human with `code-factory approve`/`reject` or through the desk); switch to autonomous only when no task waits at a gate (a gate already waiting in shadow keeps its pending button question and would block the next stage); the manager honors STOP, usage pause and the day budget; per-task `cost_usd` excludes manager and desk sessions, the day spend includes them for Claude transcripts (Codex usage unverified); `manager report` has a `closed` line.
- [ ] **Step 2: Debt files** with the exact template labels: `spike-environment-and-noise`: host pairing-code mint failure (environment, not the feature), `RuntimeWarning: 'code_factory.jobguard' found in sys.modules` on every daemon job (`process.py` runs `python -m code_factory.jobguard`), the watchdog logging `alerts not configured` at error level for every finding when `alerts: null`, releasing a never-pushed manager branch tries a remote delete. `cancel-leaves-task-worktree-and-thread`: after `cancel` plus a tick the task worktree and the T3 thread remain (`skip terminal`).
- [ ] **Step 3: Run** `make verify` (the docs gate includes the tech-debt label check). Commit `docs: record the spike results and what is deferred`.
