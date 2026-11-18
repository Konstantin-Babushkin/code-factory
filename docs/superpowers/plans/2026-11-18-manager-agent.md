# Manager Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With `yolo: true` plus a `manager:` section, a manager agent resolves discuss/plan gates and `questions` blocks in the human's place (shadow first, autonomous later), and one desk thread lets the human talk to it.

**Architecture:** The manager is its own daemon job (`code-factory manager run`), a sibling of `tick` and `watchdog`. It acts only through `Operations` (`approve` / `reject` / `answer`), exactly like an operator command, so the runner stays the only writer of `task.yaml`. Each decision is a fresh short-lived session thread (verifier-style) that reports a typed verdict through `code-factory manager verdict`. Pure rules (`manager.py`) decide candidates, forced escalation, cap, agreement. File I/O sits in `manager_store.py`; thread orchestration in `manager_run.py`.

**Tech Stack:** Python 3.14, uv, pydantic, pytest, existing `AgentIDE` port and its `FakeAgentIDE`.

**Spec:** `docs/superpowers/specs/2026-11-18-manager-agent-design.md` (approved 2026-11-18).

**Deviations from the spec** (found while reading the code; Task 10 amends the spec):
- Not a tick hook. `Operations._steer` takes `tick_lock()` (non-blocking flock, non-reentrant) and tick holds it for the whole run, so a manager inside tick would deadlock. A separate daemon job is the lock-correct place and leaves the 1445-line `tick.py` alone.
- Manager gates reuse `GateMode.HUMAN` (no new gate mode). With `manager` configured, the YOLO rewrite keeps `HUMAN` gates (and `on_reject`) on agent stages; that is what makes rollback automatic.
- "Config load fails without the global soul" becomes "`manager run` fails loudly": config does not know the customizations dir (env).
- `JournalEntry` gains typed `event` and `outcome` fields; the runner needs them to tell `questions` from `needs_human` and approve from reject.

## Global Constraints

- Gate: `make verify` (ruff, format, mypy strict, import-linter, markers, pytest). State the command and the result line. Never claim done without it.
- No `Any`, no `dict[str, Any]`, no docstrings or comments except a non-obvious why. Positive boolean names.
- No stage-id or status string literals outside `status.py` / `lifecycle.py` (AST guard in `tests/test_architecture.py`): use `Status.X`, `StageKind`, `GateMode`.
- `manager.py` and `manager_store.py` make no subprocess or network calls: add both to the ARCH-02 list in `pyproject.toml` (`manager_run` cannot be listed, see the debt file). `lifecycle.py` imports nothing new.
- Constants, not config knobs: `MAX_MANAGER_TURNS_PER_STAGE = 3`, `PRECEDENT_LIMIT = 10`, `MANAGER_GRACE = timedelta(minutes=30)`.
- Manager model must differ from `t3` provider/model (same rule as the verifier).
- Decision log, run records, desk id live in the task store under `manager/` (L13). Only the runner writes them.
- Commits: Conventional Commits, normal prose, one logical unit per task, each ending with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- File debt found on the way in `docs/tech_debt/active/` (TEMPLATE.md); state in the final reply whether any item was filed.

## Review Focus

- Manager thread vanishes or fails mid-run: decision becomes `escalate`, task untouched. Test in Task 7.
- Human approves while a manager run is in flight: applying raises `IllegalTransitionError`, nothing is applied twice, decision still logged. Task 7.
- Tick holds the lock when the manager applies (`LockHeldError`): verdict file survives, apply retried next run, no decision recorded early. Task 7.
- Mode flips shadow to autonomous with a stored shadow verdict: it is applied once, after the cap is rechecked. Tasks 3 and 7.
- Rebase-conflict block (`needs_human`) and a legacy blocked task with no journal outcome are never answered. Task 3.
- Manager job dead: an awaiting task alerts after `MANAGER_GRACE` instead of staying silent forever. Task 9.

---

## File structure

```
Create  src/code_factory/manager.py            pure rules: candidates, verdicts, records, soul, agreement
Create  src/code_factory/manager_store.py      file I/O under <store>/manager/, soul readers
Create  src/code_factory/manager_run.py        ManagerRunner: start/poll/settle/apply; desk thread
Create  src/code_factory/prompts/manager_floor.md      hard stops (shipped, not editable)
Create  src/code_factory/prompts/manager_decide.md     decision prompt
Create  src/code_factory/prompts/soul_starter.md       template the desk interview fills in
Create  src/code_factory/prompts/desk.md               desk thread prompt
Modify  src/code_factory/models.py             ManagerMode, ManagerConfig, FactoryConfig.manager, JournalEntry.event/outcome
Modify  src/code_factory/pipeline.py           keep human gates when a manager is configured
Modify  src/code_factory/operations.py         Actor on approve/reject/answer; journal event/outcome
Modify  src/code_factory/tick.py               journal event/outcome in _commit (nothing else)
Modify  src/code_factory/render.py             manager_prompt, desk_prompt, agreement text
Modify  src/code_factory/cli.py                `manager verdict|run|report|desk`; daemon job
Modify  src/code_factory/watchdog.py, watchdog_checks.py   manager-awaiting suppression
Modify  pyproject.toml                         ARCH-02 list
Tests   tests/test_manager.py, test_manager_store.py, test_manager_run.py (+ edits to test_pipeline, test_models, test_operator_commands, test_tick_gates, test_watchdog_checks, test_cli, factories)
Docs    decision_log.md (L49), workflow.md, overview.md, HOW_TO_DEVELOP.md (Russian), design/v0.md, the spec
```

---

### Task 1: `manager` config and gate retention

**Files:**
- Modify: `src/code_factory/models.py` (add `ManagerMode`, `ManagerConfig`, `FactoryConfig.manager`)
- Modify: `src/code_factory/pipeline.py:without_human_gates`, `resolve_pipeline`
- Test: `tests/test_models.py`, `tests/test_pipeline.py`; extend `tests/factories.make_config` with `manager: ManagerConfig | None = None`

**Interfaces:**
- Produces: `ManagerMode(StrEnum)`: `SHADOW = "shadow"`, `AUTONOMOUS = "autonomous"`.
- Produces: `ManagerConfig(FrozenModel)`: `provider: str | None = None`, `model: str | None = None`, `mode: ManagerMode = SHADOW`, `every_minutes: PositiveInt = 2`, `timeout_minutes: PositiveInt = 20`.
- Produces: `FactoryConfig.manager: ManagerConfig | None = None` and property `FactoryConfig.manager_agent: AgentChoice | None` (explicit provider+model, else the `verifier` pair, else `None`).
- Produces: `without_human_gates(stages, keeps_manager_gates: bool)`; with `True`, a `GateMode.HUMAN` gate on a `StageKind.AGENT` stage is untouched (gate and `on_reject` kept); `AUTO` gates and non-agent gates are still stripped as before.

- [ ] **Step 1: Write failing tests**
  - `test_models.py`: `test_manager_requires_yolo`; `test_manager_needs_an_explicit_model_or_a_verifier`; `test_manager_model_must_differ_from_the_implementer` (manager pair equal to `t3` raises `ValidationError`); `test_manager_defaults_to_the_verifier_pair`; `test_manager_mode_defaults_to_shadow`.
  - `test_pipeline.py`: `test_yolo_with_manager_keeps_discuss_and_plan_human_gates_and_on_reject`; `test_yolo_with_manager_still_strips_auto_gates`; `test_yolo_without_manager_is_unchanged` (existing yolo tests keep passing).
- [ ] **Step 2: Run** `uv run pytest tests/test_models.py tests/test_pipeline.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the models, a `model_validator(mode="after")` on `FactoryConfig` for the three rules, and the pipeline change; `resolve_pipeline` passes `keeps_manager_gates=config.manager is not None`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(config): manager section keeps human gates under yolo`.

### Task 2: Journal records event kind and stage outcome

**Files:**
- Modify: `src/code_factory/models.py:JournalEntry`; `src/code_factory/operations.py:_steer`; `src/code_factory/tick.py` (`_commit`, where it builds the `JournalEntry`)
- Test: `tests/test_operator_commands.py`, `tests/test_tick_gates.py`

**Interfaces:**
- Produces: `JournalEntry.event: str | None = None` (value `lifecycle.event_kind(event)`: `"approve"`, `"reject"`, `"answer"`, `"stage_done"`, ...) and `JournalEntry.outcome: Outcome | None = None` (set only for `StageDone`). Old journals without the fields still parse.

- [ ] **Step 1: Write failing tests**
  - `test_operator_approve_journals_event_approve`; `test_operator_answer_journals_event_answer`.
  - `test_stage_done_questions_journals_outcome_questions`; `test_stage_done_needs_human_journals_outcome_needs_human` (via the existing tick rig).
  - `test_journal_line_without_event_still_parses`.
- [ ] **Step 2: Run** `uv run pytest tests/test_operator_commands.py tests/test_tick_gates.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the two optional fields and set them in both places that build an entry for an event.
- [ ] **Step 4: Run** the same command plus `uv run pytest tests/test_task_store.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(journal): record event kind and stage outcome`.

### Task 3: Pure manager rules

**Files:**
- Create: `src/code_factory/manager.py`; Modify: `pyproject.toml` (ARCH-02 list)
- Test: `tests/test_manager.py`

**Interfaces** (all in `manager.py`, imports only `models`, `status`, `lifecycle`, `ports`-free):
- `VerdictKind(StrEnum)`: `APPROVE`, `REJECT`, `ANSWER`, `ESCALATE`.
- `ManagerVerdict(FrozenModel)`: `verdict: VerdictKind`, `reason: str` (min length 1), `clauses: list[str] = []`, `reject_notes: str | None = None`, `answer_text: str | None = None`; validator: `REJECT` needs non-blank `reject_notes`, `ANSWER` needs non-blank `answer_text`.
- `CandidateKind(StrEnum)`: `GATE`, `QUESTIONS`, `NEEDS_HUMAN`. `Candidate(task_id: str, stage: str, kind: CandidateKind, journal_len: int)` with property `decision_id -> str` = `f"{task_id}-{stage}-{journal_len}"`.
- `find_candidate(task: Task, pipeline: Pipeline, journal: Sequence[JournalEntry]) -> Candidate | None`: `lifecycle.waiting_at_thread_gate` gives `GATE`; `Status.BLOCKED` maps the last journal entry's `outcome` (`QUESTIONS` gives `QUESTIONS`; `NEEDS_HUMAN`, or a missing outcome, gives `NEEDS_HUMAN`); everything else `None`.
- `DecisionRecord(FrozenModel)`: `kind: Literal["decision"]`, `decision_id`, `task_id`, `stage`, `journal_len: int`, `mode: ManagerMode`, `verdict: ManagerVerdict`, `soul_hash: str`, `thread_id: str | None`, `is_applied: bool`, `forced_reason: str | None`, `at: AwareDatetime`. `HumanOutcomeRecord`: `kind: Literal["human_outcome"]`, `decision_id`, `outcome: VerdictKind`, `at`. `type ManagerRecord = DecisionRecord | HumanOutcomeRecord`, discriminated on `kind`.
- `settle_verdict(verdict: ManagerVerdict, candidate: Candidate, applied_turns: int) -> tuple[ManagerVerdict, str | None]`: returns the verdict (or a forced `ESCALATE` carrying the original in its reason) and the forced reason. Forces when: kind `NEEDS_HUMAN`; non-escalate with no `clauses`; verdict does not fit the kind (`GATE` takes approve/reject/escalate, `QUESTIONS` takes answer/escalate); `REJECT`/`ANSWER` with `applied_turns >= MAX_MANAGER_TURNS_PER_STAGE`.
- `applied_turns(records: Sequence[ManagerRecord], task_id: str, stage: str) -> int`: applied `REJECT`/`ANSWER` decisions.
- `Action(StrEnum)`: `NONE`, `RUN`, `APPLY_STORED`. `next_action(records: Sequence[ManagerRecord], candidate: Candidate, mode: ManagerMode) -> Action`: no decision gives `RUN`; applied or `ESCALATE` gives `NONE`; stored `SHADOW` decision while mode is `AUTONOMOUS` gives `APPLY_STORED`; otherwise `NONE`.
- `Soul(FrozenModel)`: `text: str`, `hash: str` (first 12 hex of sha256). `assemble_soul(floor: str, global_soul: str, project_soul: str | None) -> Soul`; later layers come later in the text under fixed headings, floor first.
- `AgreementReport(FrozenModel)`: `approved_total`, `approved_agreed`, `rejected_total`, `rejected_agreed`, `escalated_then_approved`, `escalated_then_rejected`, `undecided_by_human` (all `int`). `agreement_report(records) -> AgreementReport`: counts shadow decisions only; escalations count in neither agreement line.
- `is_awaiting_manager(candidate: Candidate | None, records, mode: ManagerMode | None, entered_at: datetime | None, now: datetime) -> bool`: true only in `AUTONOMOUS`, a candidate exists, no `ESCALATE` decision for it, and `now - entered_at < MANAGER_GRACE`.

- [ ] **Step 1: Write failing table tests** named as requirements:
  - `find_candidate`: waiting at discuss gate gives `GATE`; blocked with outcome `QUESTIONS` gives `QUESTIONS`; blocked with outcome `NEEDS_HUMAN` gives `NEEDS_HUMAN`; blocked with no outcome gives `NEEDS_HUMAN`; queued, running, waiting at the PR gate give `None`; `decision_id` changes when the journal grows.
  - `settle_verdict`: approve with a clause passes through; approve with no clause is forced with reason naming the missing clause; `NEEDS_HUMAN` candidate is forced even for a valid answer; 3 applied turns force a reject but not an approve; answer verdict on a `GATE` candidate is forced.
  - `ManagerVerdict`: reject without notes and answer without text raise.
  - `next_action`: the five cases above.
  - `agreement_report`: approve/approve is agreed; approve then human reject is not; escalate then human approve counts only in `escalated_then_approved`; a decision with no human outcome counts in `undecided_by_human`; non-shadow decisions ignored.
  - `is_awaiting_manager`: false in shadow; false after `MANAGER_GRACE`; false after an escalate decision; true otherwise.
  - `assemble_soul`: floor text precedes global precedes project; equal inputs give equal hash; changed project text changes the hash; `None` project soul is omitted.
- [ ] **Step 2: Run** `uv run pytest tests/test_manager.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `manager.py` and add `code_factory.manager` to ARCH-02 in `pyproject.toml`.
- [ ] **Step 4: Run** `uv run pytest tests/test_manager.py tests/test_architecture.py -q` and `uv run lint-imports`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(manager): pure rules for candidates, verdicts, cap and agreement`.

### Task 4: Manager store

**Files:**
- Create: `src/code_factory/manager_store.py`; Modify: `pyproject.toml` (ARCH-02)
- Test: `tests/test_manager_store.py` (real files under `tmp_path`)

**Interfaces:**
- `ManagerRun(FrozenModel)`: `decision_id`, `task_id`, `stage`, `kind: CandidateKind`, `branch`, `thread_id`, `agent_run_id: str | None`, `nudged: bool = False`, `started_at: AwareDatetime`.
- `GlobalSoulMissingError(Exception)` carrying the expected path.
- `ManagerStore(tasks_dir: Path, customizations_dir: Path | None)`:
  - `append_record(record: ManagerRecord) -> None` (one JSON line, atomic append, `manager/decisions.jsonl`); `read_records() -> list[ManagerRecord]` (a corrupt line raises `StoreError`, never skipped silently).
  - `write_run(run: ManagerRun) -> None`; `read_run(decision_id: str) -> ManagerRun | None` (`manager/runs/<decision_id>/run.json`).
  - `run_dir(decision_id: str) -> Path`; `write_verdict(decision_id: str, verdict: ManagerVerdict) -> None`; `read_verdict(decision_id: str) -> ManagerVerdict | None` (invalid file reads as `None`).
  - `read_global_soul() -> str` raising `GlobalSoulMissingError` when `customizations_dir` is `None` or `soul.md` is absent; `read_project_soul() -> str | None` (`<tasks_dir>/soul.md`); `write_project_soul(text: str) -> None`.
  - `read_desk_thread() -> str | None`; `write_desk_thread(thread_id: str) -> None`.

- [ ] **Step 1: Write failing tests:** `test_records_round_trip_in_order`; `test_corrupt_decision_line_raises_store_error`; `test_run_record_round_trips`; `test_invalid_verdict_file_reads_as_none`; `test_global_soul_missing_names_the_expected_path`; `test_global_soul_unset_customizations_dir_raises`; `test_project_soul_absent_is_none`; `test_desk_thread_round_trips`.
- [ ] **Step 2: Run** `uv run pytest tests/test_manager_store.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** with `fsutil.write_text_atomic` for whole-file writes and `append_block`-style single-line appends for the log.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(manager): store for decisions, runs, soul and desk thread`.

### Task 5: Operations carry an actor

**Files:**
- Modify: `src/code_factory/operations.py` (`approve`, `reject`, `answer`, `_reject`)
- Test: `tests/test_operator_commands.py`

**Interfaces:**
- Produces: `Actor(StrEnum)`: `OPERATOR = "operator"`, `MANAGER = "manager"`. `approve(task_id, actor: Actor = Actor.OPERATOR)`, `reject(task_id, notes, needs_respec, actor: Actor = Actor.OPERATOR)`, `answer(task_id, text, actor: Actor = Actor.OPERATOR)`. Journal reason is `f"{actor.value} approve"` etc.; feedback and notes headings say `Manager` instead of `Operator` for the manager. Defaults keep every existing call and assertion unchanged.

- [ ] **Step 1: Write failing tests:** `test_manager_approve_journals_reason_manager_approve`; `test_manager_reject_writes_manager_feedback_and_counts_no_attempt`; `test_manager_answer_writes_manager_feedback`; existing operator tests untouched.
- [ ] **Step 2: Run** `uv run pytest tests/test_operator_commands.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the parameter and wording.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(operations): record who approved, rejected or answered`.

### Task 6: Prompts and rendering

**Files:**
- Create: `prompts/manager_floor.md`, `prompts/manager_decide.md`, `prompts/soul_starter.md`, `prompts/desk.md`
- Modify: `src/code_factory/render.py`
- Test: `tests/test_render.py`

**Interfaces:**
- `ManagerPromptInputs` (frozen dataclass): `decision_id`, `task_id`, `stage`, `kind: CandidateKind`, `soul: str`, `artifacts: Mapping[str, str]` (spec, plan, questions, answers, feedback as present), `precedents: Sequence[str]`.
- `manager_prompt(template: str, inputs: ManagerPromptInputs) -> str` (stdlib `string.Template`, L14): includes the soul, artifacts, precedents, the allowed verdicts for the kind, and the exact command `code-factory manager verdict <decision_id> --file <path>` with the verdict JSON shape.
- `desk_prompt(template: str, tasks_dir: Path, soul_path: Path) -> str`; `agreement_text(report: AgreementReport) -> str` (one line per verdict kind, per the spec's report rules).
- `reject_note_blocks(brief: str) -> list[str]`: the `## Reject notes ...` blocks of a task's brief file, oldest first.
- Floor text content: the hard stops listed in the spec's Soul section, one bullet each, plus "an unsure or uncited decision is `escalate`". `manager_decide.md`: the verdict must cite soul clauses; never approve on a guess; a question the manager cannot answer from the soul and the files is `escalate`.

- [ ] **Step 1: Write failing tests:** `test_manager_prompt_contains_soul_artifacts_and_verdict_command`; `test_manager_prompt_for_questions_allows_answer_not_approve`; `test_manager_prompt_lists_precedents_newest_first`; `test_reject_note_blocks_returns_only_reject_notes`; `test_agreement_text_separates_approve_and_reject_lines`; `test_desk_prompt_names_store_and_soul_paths`.
- [ ] **Step 2: Run** `uv run pytest tests/test_render.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the functions and write the four prompt files.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(manager): decision, floor, starter and desk prompts`.

### Task 7: Manager runner

**Files:**
- Create: `src/code_factory/manager_run.py`; Modify: `pyproject.toml` (ARCH-02)
- Test: `tests/test_manager_run.py` (use `tests/tick_harness.rig_for`, `FakeAgentIDE`, `FakeSourceControl`; write verdicts with `ManagerStore.write_verdict`)

**Interfaces:**
- `ManagerReport(frozen dataclass)`: `started: list[str]`, `settled: list[str]`, `skipped: list[str]` (decision ids).
- `ManagerRunner(store: TaskStore, manager_store: ManagerStore, operations: Operations, ide: AgentIDE, source_control: SourceControl, now: Callable[[], datetime])`.
- `ManagerRunner.advance(config: FactoryConfig) -> ManagerReport`: returns an empty report when `config.manager` is `None`. Reads the global soul first (missing raises `GlobalSoulMissingError`). Per task, isolated so one failure never stops the others (log with `task_id`, `decision_id`, never the prompt): `find_candidate`, then `next_action`:
  - `RUN`: no run record, adopt `ide.find_thread(checkout, branch, task_id)` or `start_thread` on the manager agent with a `ThreadSpec(title=session_title(task.id, "manager", task.title), worktree_base=task.branch, branch=f"{task.branch}-mgr-{journal_len}", task_id=task.id, agent=config.manager_agent)`; write the run record right after the thread id is known. A task with no `branch` is skipped with a warning. With a run record, poll: `ide.show`; settle when a verdict file exists and `is_settled(state)`. Otherwise `turn_state` decides: busy waits; failed, thread gone, agent waiting for input, `timeout_minutes` exceeded, or no verdict after one nudge each become a forced `ESCALATE` decision with the reason. After settling, release the session worktree with `source_control.clean_up` (branch guarded), as `AgentExecutor._release_session` does.
  - Settling: `settle_verdict` with `applied_turns` from the log, then in `AUTONOMOUS` call `operations.approve|reject|answer(..., actor=Actor.MANAGER)`, then `append_record(DecisionRecord(is_applied=True))`. In `SHADOW` or `ESCALATE` append with `is_applied=False` and apply nothing.
  - `APPLY_STORED`: same settle (cap rechecked) and apply, appending a new autonomous record.
  - `LockHeldError` from an operation: log, append nothing, keep the verdict file; the next run retries. `IllegalTransitionError`: log, append the decision with `is_applied=False`.
  - Shadow outcomes: every shadow decision lacking a `HumanOutcomeRecord` whose task journal is longer than `journal_len` gets one when `journal[journal_len].event` is `approve` or `reject` (via `lifecycle.event_kind`).
- Precedents: a private function gathers `reject_note_blocks(store.read_brief(...))` and `store.read_answers(...)` across tasks, newest task first, capped at `PRECEDENT_LIMIT`.
- Desk: `ensure_desk_thread(config: FactoryConfig, manager_store: ManagerStore, ide: AgentIDE, tasks_dir: Path) -> str` returns the stored thread id, or starts one with reserved pseudo-task id `T-0000`, title `T-0000 manager desk`, branch `cf/manager-desk`, the manager agent, and `desk_prompt`; idempotent via `find_thread`. Verify `task_number("T-0000")` satisfies `ThreadSpec.__post_init__` first; if not, stop and raise a spec question rather than relaxing `ThreadSpec`.

- [ ] **Step 1: Write failing tests**, each with a rig task waiting at the discuss gate (autonomous unless noted):
  - `test_shadow_decision_is_logged_and_the_task_keeps_waiting`; `test_shadow_records_the_human_outcome_after_the_human_approves`.
  - `test_autonomous_approve_moves_the_task_on_with_reason_manager_approve`; `test_autonomous_reject_requeues_on_reject_stage_with_notes`.
  - `test_questions_block_is_answered_and_requeued_at_the_same_stage`.
  - `test_needs_human_block_is_escalated_without_starting_a_thread`.
  - `test_verdict_without_clauses_is_escalated_and_nothing_applied`.
  - `test_fourth_manager_reject_on_one_stage_is_escalated`.
  - `test_thread_gone_escalates_and_leaves_the_task_unchanged`; `test_run_past_timeout_escalates`; `test_no_verdict_after_one_nudge_escalates`.
  - `test_replayed_advance_after_a_crash_adopts_the_thread_and_starts_no_second_one` (thread exists, no run record).
  - `test_human_approving_mid_run_is_not_applied_twice`.
  - `test_lock_held_keeps_the_verdict_and_applies_on_the_next_advance`.
  - `test_flip_to_autonomous_applies_the_stored_shadow_verdict_once`.
  - `test_advance_is_a_no_op_without_a_manager_section`; `test_missing_global_soul_raises`.
  - `test_ensure_desk_thread_is_idempotent`.
- [ ] **Step 2: Run** `uv run pytest tests/test_manager_run.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `manager_run.py`; split decide from act (one pure-ish settle step, one apply step), keep each function at one level.
- [ ] **Step 4: Run** `uv run pytest tests/test_manager_run.py -q`, then `uv run lint-imports`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(manager): runner starts, settles and applies manager decisions`.

### Task 8: CLI and daemon job

**Files:**
- Modify: `src/code_factory/cli.py` (`build_parser`, handlers, `daemon_jobs`, handler table at ~line 757)
- Test: `tests/test_cli.py`, `tests/test_daemon.py`

**Interfaces:**
- `code-factory manager verdict <decision_id> --file <path>`: validates the file as `ManagerVerdict`, requires an existing run record, writes `verdict.json`; invalid input prints the pydantic problems and exits `EXIT_OPERATION_ERROR` so the agent can fix and retry.
- `code-factory manager run`: builds `ManagerRunner` (same collaborators as `Operations`/`Tick`), calls `advance`, prints a one-line summary; exit non-zero on `GlobalSoulMissingError` with the expected path in the message.
- `code-factory manager report`: prints `agreement_text(agreement_report(records))`.
- `code-factory manager desk`: prints the desk thread id and link after `ensure_desk_thread`.
- `daemon_jobs(tick, watchdog, tasks_dir, environ, manager: ManagerConfig | None)` adds `Job(name="manager", argv=(*base_argv, "manager", "run"), env=dict(environ), every=timedelta(minutes=manager.every_minutes), timeout=timedelta(minutes=manager.timeout_minutes), first_delay=timedelta())` only when a manager is configured. The tick job's env stays token-free as today; the manager job env also uses `without_alert_token` (it never alerts).

- [ ] **Step 1: Write failing tests:** `test_manager_verdict_writes_a_valid_file`; `test_manager_verdict_rejects_reject_without_notes`; `test_manager_verdict_refuses_unknown_decision`; `test_manager_run_without_global_soul_exits_nonzero_naming_the_path`; `test_manager_report_prints_per_verdict_lines`; `test_daemon_jobs_adds_manager_job_only_when_configured`.
- [ ] **Step 2: Run** `uv run pytest tests/test_cli.py tests/test_daemon.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the four handlers and the job.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cli): manager verdict, run, report and desk commands`.

### Task 9: Watchdog stays quiet while the manager works, loud when it does not

**Files:**
- Modify: `src/code_factory/watchdog_checks.py` (`WatchdogSnapshot`, `task_event_alerts`), `src/code_factory/watchdog.py` (snapshot build, constructor)
- Test: `tests/test_watchdog_checks.py`, `tests/test_watchdog.py`

**Interfaces:**
- Consumes: `manager.is_awaiting_manager`, `ManagerStore.read_records`.
- Produces: `WatchdogSnapshot.manager_awaiting: frozenset[str] = frozenset()`; `task_event_alerts` skips those task ids. `Watchdog` gets `manager_records: Callable[[], list[ManagerRecord]]` (defaults to an empty list) so unrelated callers and tests stay unchanged. Unreadable decision log logs `watchdog input unreadable` and treats nobody as awaiting (alerts fire as today).

- [ ] **Step 1: Write failing tests:** `test_task_awaiting_an_autonomous_manager_does_not_alert`; `test_escalated_task_alerts_as_needs_human`; `test_task_awaiting_longer_than_the_grace_alerts`; `test_shadow_mode_gates_alert_as_today`.
- [ ] **Step 2: Run** `uv run pytest tests/test_watchdog_checks.py tests/test_watchdog.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(watchdog): hold needs-human alerts while the manager decides`.

### Task 10: Docs, spec amendment, live checklist

**Files:**
- Modify: `docs/architecture/decision_log.md` (new `## L49 — Manager agent for YOLO mode`, amends L47 and L04, with the residuals below), `docs/architecture/workflow.md` (manager sequence diagram), `docs/architecture/overview.md` (main pieces), `docs/HOW_TO_DEVELOP.md` (Russian section: soul, shadow, desk, rollback), `docs/design/v0.md` (config line near 457), the spec (daemon job instead of tick hook; `manager run` fails loudly without a global soul; reuse of `GateMode.HUMAN`).
- Create: `docs/tech_debt/active/2026-11-18-manager-decision-record-after-apply.md` (crash between apply and record leaves an audit gap; the task journal still shows `manager approve`; Severity `must`, Effort `low`).

- [ ] **Step 1: Write the L49 entry** following L47's shape: decision, not chosen (tick hook, single thread, per-task manager), residuals (audit gap, floor semantics rely on model compliance, shadow compares verdicts only, desk and store access in the container UNVERIFIED), rollback.
- [ ] **Step 2: Run** `make verify`. Expected: result line with all gates green.
- [ ] **Step 3: Live smoke checklist** in the L49 residuals, to run once by a human with the real `t3`: `code-factory manager desk` creates a thread (title rule), the desk agent can read the store and run `code-factory`, a shadow decision on a real discuss gate shows in `manager report`. Mark each UNVERIFIED until run.
- [ ] **Step 4: Commit** `docs: record L49 manager agent and its residuals`.

---

## Self-review notes

- Spec coverage: config and rollback (T1, T7 no-op, T10); gates and mode live (T1, T7); `questions` and `needs_human` (T2, T3, T7); cap and forced escalation (T3, T7); shadow, agreement, human outcome (T3, T7, T8); soul layers and floor (T3, T4, T6, T8); decision log (T3, T4, T7); desk (T6, T7, T8); alerts (T9); docs (T10). Preconditions for "unverified" spec items are named in T7 (desk title rule), T9 (alert grace), T10 (container access).
- Names are consistent across tasks: `ManagerVerdict`, `Candidate`, `DecisionRecord`, `HumanOutcomeRecord`, `ManagerRun`, `ManagerStore`, `ManagerRunner.advance`, `Actor`.
- Not covered by design: automatic soul learning, embeddings, deciding `failed` or `held` tasks (spec non-goals).
