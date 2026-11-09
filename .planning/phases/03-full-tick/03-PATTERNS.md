# Phase 3: Full Tick - Pattern Map

**Mapped:** 2026-11-09
**Files analyzed:** 27
**Analogs found:** 24 / 27

No RESEARCH.md. File list derived from 03-CONTEXT.md (D-01..D-16, Integration Points) and the requirement re-map.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/code_factory/models.py` (edit: `RunLease` grows, `Task.not_before`, `Task.cost_usd`, `FactoryConfig` price table + runs cap) | model | transform | itself (`RunLease` 92-95, `Task` 108-129, `FactoryConfig` 184-200) | exact |
| `src/code_factory/lifecycle.py` (edit: `run_id` on `StageDone`/`RunFailed`, `_run_failed` to queued, `decide_dispatches` honors `not_before`) | service (pure rules) | transform | itself (`_run_failed` 240-262, `_stage_done` 226-237, `decide_dispatches` 399-432) | exact |
| `src/code_factory/reports.py` (edit: `questions` on `StageReport`) | model | transform | itself (`StageReport` 22-23) | exact |
| `src/code_factory/health.py` | utility (pure) | transform | `lifecycle.py` (pure fns over models; `decide_dispatches` shape) | role-match |
| `src/code_factory/stages/registry.py` | service | request-response | `cli.py` `HANDLERS` dict (309-321); `reports.py` `BUILTIN_REPORTS` (36-40) | role-match |
| `src/code_factory/stages/agent.py` | service (executor) | request-response, polling | `clients/t3.py` + `ports.AgentIDE`; lease from `lifecycle.Dispatch` | partial |
| `src/code_factory/stages/command.py` | service (executor) | file-I/O, detached process | `process.py` `run` (env/redact/log); `task_store.write_text_atomic` | partial |
| `src/code_factory/stages/rebase.py` | service (executor) | request-response | `clients/git.py` rebase/continue/abort (79-112) + agent executor | partial |
| `src/code_factory/stages/publish_pr.py` | service (executor) | request-response | `ports.CodeHost`, `clients/git.py` `push`; replay-safe `find_pr` | role-match |
| `src/code_factory/tick.py` | service (orchestrator) | event-driven loop | `operations.py` `plan_tick` (258-281) + `_steer` (176-223) | role-match |
| `src/code_factory/render.py` or in `pipeline.py` (prompt/pr_body rendering, D-08/D-12) | utility | transform | `pipeline.py` `prompt_messages` (207-215), `read_prompt` (79-83) | role-match |
| `src/code_factory/prompts/pr_body.md` (+ prompts edits) | config (template) | transform | `prompts/implement.md` | exact |
| `src/code_factory/default_pipeline.yaml` (edit: order D-10) | config | n/a | itself | exact |
| `src/code_factory/task_store.py` (edit: run dirs, atomic report write, `answers.md`/`questions.md`, lease save) | store | file-I/O | itself (`write_text_atomic` 107-119, `save_transition` 291-296, `read_artifacts` 329-335) | exact |
| `src/code_factory/operations.py` (edit: `answer`, `retry`, `stop`/`start`, `report`, tick wiring) | service | request-response | `Operations._steer` (176-223), `approve`/`hold` (158-174) | exact |
| `src/code_factory/cli.py` (edit: `report`, `stop`, `start`, `answer`, `retry`, real `tick`; `LOG_FIELDS`) | controller | request-response | `build_parser` (81-136), `HANDLERS`, `main` (324-350) | exact |
| `src/code_factory/ports.py` (edit only if caller needs, L23) | port | request-response | itself | exact |
| `tests/fakes.py` (edit: scripted run states, `FakeGit` or git port) | test double | in-memory | `FakeAgentIDE`/`FakeCodeHost` (72-182) | exact |
| `tests/test_lifecycle.py` (edit: `run_id` replay table, `_run_failed` rows) | test | table | itself (`Case` 71-77, `done()` 61-68) | exact |
| `tests/test_health.py` | test | table | `tests/test_dispatch.py` | role-match |
| `tests/test_stage_{agent,command,rebase,publish_pr}.py` | test | fake-driven | `tests/test_ports_contract.py`, `tests/test_git_client.py` | role-match |
| `tests/test_tick.py` (crash windows, ESTOP, WIP cap, replay) | test | fake-driven | `tests/test_show_and_tick.py`, `tests/test_dispatch.py` | role-match |
| `tests/test_report_command.py`, `test_operator_commands.py` (answer/retry/stop) | test | request-response | `tests/test_operator_commands.py` | exact |
| `tests/test_architecture.py` + `pyproject.toml` contracts (stages, health) | test/config | AST + import-linter | itself (`PORTS_IMPORT_ALLOWLIST` 18; contracts 90-150) | exact |
| `tests/test_smoke_tick.py` (SC7 opt-in) | test (smoke) | docker, real run | `tests/test_smoke_t3.py` | exact |
| `docs/architecture/decision_log.md` L24, `docs/design/v0.md`, tech-debt/idea files | docs | n/a | existing Lxx entries; `docs/tech_debt/TEMPLATE.md` | exact |
| token-count / cost boundary (D-13, only if source found) | client | file-I/O parse | `clients/t3.py` private pydantic model | partial |

## Pattern Assignments

### `models.py` edits (model, transform)

**Analog:** itself. Persisted shapes are `FrozenModel` (frozen, `extra="forbid"`), so every new field needs a default or old `task.yaml` breaks (D-01/D-03 are "costly" reversibility).

Current lease (models.py:92-95), to extend with baseline run id, T3 run id, `nudged`; `sent_at` becomes nullable (D-01):
```python
class RunLease(FrozenModel):
    id: str
    sent_at: AwareDatetime
    heartbeat_at: AwareDatetime | None = None
```
`Task` additions go beside `run`/`last_error`/`cost_usd` (models.py:127-129) with defaults, e.g. `not_before: AwareDatetime | None = None`. Keep `check_resume_status`/`check_stage_presence` validators (131-145) untouched. Price table and runs cap: add a `FrozenModel` like `BackoffConfig`/`BudgetConfig` (165-172) and a field on `FactoryConfig` (184-200) with `Field(default_factory=...)`.

Existing frozen dataclasses for non-persisted values: `Clean`/`Conflict`/`ThreadSpec` (models.py:252-291). Use that style for executor result types (`Started`, `Polling`, `Finished`).

### `lifecycle.py` edits (pure rules, transform)

**Analog:** itself. Imports are allowlisted to `models`, `status`, `dataclasses`, `enum`, `typing`, `collections.abc` (tests/test_architecture.py:9-16). No `datetime` import; `not_before` compare must take `now` as an argument.

Event with run identity (D-02), copy the dataclass style (lifecycle.py:42-55):
```python
@dataclass(frozen=True, slots=True)
class StageDone:
    outcome: Outcome
    max_attempts: int
    max_ambiguity: float
    gate_value: float | None = None
    error: str | None = None
```
Add `run_id: str` first. Mismatch check goes beside the status guard, using `_illegal` (126-127, 227-228):
```python
def _stage_done(task, event, pipeline):
    if task.status is not Status.RUNNING:
        _illegal(task, event)
```
`_run_failed` (240-262): replace the `Status.RUNNING` / `attempt + 1` return with `Status.QUEUED`, same stage, `not_before` set. Backoff end cannot be computed in lifecycle without `now`: carry `not_before: AwareDatetime` on `RunFailed` (computed by tick or a pure helper in `health`/`backoff`). Keep the failure-count branch (245-253) unchanged (L22).

`_with(...)` (130-131) is the only way tasks are rebuilt; pass `not_before=None` on `_advance`, `_stage_done_*`, `_retry`, `_cancel` so stale backoff never leaks.

`decide_dispatches` (399-432) + `DecisionReason` (362-370): add `BACKOFF = "backoff"`; candidates with `not_before > now` get `DispatchDecision(task.id, None, DecisionReason.BACKOFF)`. Signature gains `now`. Operations.plan_tick (operations.py:258-262) is the only caller.

**Tests:** replay table in `tests/test_lifecycle.py` using the `Case` dataclass (71-77) and `done()` helper (61-68): replayed `StageDone` with old `run_id` after advance -> `IllegalTransitionError`; same event twice does not double count `stage_attempts`.

### `health.py` (pure utility, transform)

**Analog:** `lifecycle.py` pure style plus `DecisionReason`/`DispatchDecision` result types (362-378). Inputs: `Task`, `ThreadState`/heartbeat timestamp, `FactoryConfig`, `now`. Output: a `StrEnum` verdict (healthy / stalled / timed_out) as frozen dataclass. Imports allowed: `models`, `status`, stdlib only. Import-linter forbidden: `lifecycle`, `task_store`, `subprocess`, `socket`, `urllib` (same list as pyproject.toml:114-124). Do not name stages: timeouts come from `config.stage_timeout_minutes[task.stage]` (dict keyed by stage, models.py:196) so the AST name guard stays quiet.

### `stages/*.py` (executors)

**Shape to impose (no existing analog for the two-phase protocol):** one `Protocol` in `stages/registry.py`:
```python
class StageExecutor(Protocol):
    def start(self, ctx: StageContext) -> StartResult: ...
    def poll(self, ctx: StageContext) -> PollResult: ...
```
`registry.py` maps `StageKind -> executor`, copying the exhaustive dict style of `BUILTIN_REPORTS` (reports.py:36-40) and `HANDLERS` (cli.py:309-321). Dispatch by `StageKind` only; never by stage name (AST guard `NAME_EXEMPT_DIRS = {"clients"}` tests/test_architecture.py:20 does not exempt `stages`).

Import rules: `stages` -> `models`, `ports`, `clients.git` only through an injected object, `reports`, `process`; never `task_store` (SC1, new import-linter contract). So executors receive plain data (`StageContext`: task, stage spec, run dir `Path`, rendered prompt, config) and return result dataclasses; `tick.py` does all saves.

Dependencies injected at construction, the same way `Operations.__init__` takes `projects` (operations.py:93-98). Collaborators are built in `cli.main` (cli.py:337-341); extend that seam with a keyword param like `projects`, so tests inject fakes without monkeypatch.

#### `stages/agent.py` (request-response + polling)

Lease-before-send sequence (D-01) uses these port calls (ports.py:61-68): `find_thread`, `start_thread`, `send`, `show`. Replay-safe thread creation pattern already established in ports/fakes: `ThreadBranchTaken` on a second `start_thread` (ports.py:28-32, fakes.py:93-95) -> adopt via `find_thread`. `AgentIDEOutcomeUnknown` (ports.py:18-19) -> check `find_thread` / `show().latest_run_id` before repeating.

Reconcile rule (D-01): lease with `sent_at is None` -> compare `show(thread).latest_run_id` to lease baseline; changed = adopt, same = resend. `ThreadState` fields to use: `status`, `last_activity`, `last_message`, `latest_run_id`, `active_run_id` (models.py:220-229). `ThreadStatus.WAITING_FOR_ANSWER` -> `questions.md` from `last_message` (D-06); `IDLE` with no `report.json` -> nudge once (D-07) then `RunFailed`.

Prompt rendering (D-08): `string.Template` with `safe_substitute`/`substitute`, placeholders validated at load by `prompt_messages` (pipeline.py:207-215):
```python
def prompt_messages(stage: StageSpec, text: str) -> list[str]:
    template = Template(text)
    if not template.is_valid():
        return ["prompt has an invalid placeholder"]
    allowed = set(stage.consumes) | BUILTIN_PLACEHOLDERS
```
`BUILTIN_PLACEHOLDERS = {"produces_schema","feedback","task"}` (pipeline.py:25). Rendering reuses the same identifiers; `$produces_schema` comes from the report model (`report_model_for(stage).model_json_schema()`, reports.py:71-76). Shipped prompt text to match, `prompts/implement.md` 6-19 (`$spec`, `$plan`, `$feedback`, final line `code-factory report $task implement --file <path>`), and note: that last line hard-codes the stage name `implement`; D-08 prompts stay concise.

#### `stages/command.py` (file-I/O, detached)

No analog for detached start. Reuse the logging/redaction conventions of `process.py` (constant message, data in `extra`, never argv or output; see 02-PATTERNS "Redaction + logging"). Use `subprocess.Popen(..., start_new_session=True)` writing `pid`, `verify.log`, `exit_code` inside `runs/NN-<stage>/` (D-04). `start()` returns without relaunch if pid/exit files exist. `run` default: when `StageSpec.run is None`, use `config.target.verify_command` (models.py:152, default_pipeline.yaml header comment line 4). Result is `VerifyLog` (reports.py:26-28): `exit_code`, `output_tail`. Atomic file creation: `task_store.write_text_atomic` (107-119) lives in the store, which `stages` must not import; give tick the write step or duplicate nothing: executor returns data, tick/store writes.

Note: `process.py` is not on the stages-forbidden list, but its `run` is blocking (`timeout` kill); do not use it for the detached launch.

#### `stages/rebase.py` (hybrid, D-09)

Analog for git calls (clients/git.py:79-112), results are `Clean | Conflict` (models.py:284-291):
```python
def rebase(self, worktree: Path, base_ref: str) -> Clean | Conflict:
    self._ref(base_ref, "rebase")
    if self.rebase_in_progress(worktree):
        return Conflict(self._unmerged(worktree))
    ...


def continue_rebase(self, worktree: Path) -> Clean | Conflict: ...  # Conflict if markers remain
def abort_rebase(self, worktree: Path) -> None: ...  # no-op if none in progress
```
`rebase` is already replay-safe (returns `Conflict` when a rebase is in progress). Plan as a second driver that composes the agent executor's lease/poll helpers (D-09 says reuse, not copy): factor the shared lease/nudge/poll code into a function module `stages/agent_run.py` used by both. On exhaustion: `abort_rebase`, return outcome `needs_human` with file list in `questions` (D-06). Result `RebaseResult(base_sha, conflicted_files)` (reports.py:31-33).

#### `stages/publish_pr.py` (request-response, replay-safe)

Order (D-12): `commit_leftovers` (git.py:114) -> `push` (git.py:130, `PushRejected` is the typed error) -> `find_pr(head)` -> `create_draft_pr` -> on `PrAlreadyExists` use its `.url` (ports.py:42-48) or `find_pr`. Fake behavior to test against: `FakeCodeHost.create_draft_pr` raises `PrAlreadyExists` only if existing PR state is OPEN/CHANGES_REQUESTED (fakes.py:147-156). Body from `pr_body.md` template (see below). PR state mapping at the gate (D-11), enum `PrState` (models.py:241-245): merged -> `Approve`, closed -> `Cancel`, changes_requested -> `Reject` with fixed note; poll by `CodeHost.pr_state(url)`.

### `tick.py` (orchestrator, event-driven)

**Analog:** `Operations.plan_tick` (operations.py:258-281) for load + decide + per-decision log; `Operations._steer` (176-223) for the transition-save-log sequence. Copy this sequence for every event tick applies:
```python
with self.store.tick_lock():
    pinned = self.store.load_pinned(task_id)
    old = pinned.task
    new = lifecycle.transition(old, event, pinned.pipeline)
    entry = JournalEntry(
        at=at,
        from_stage=old.stage,
        from_status=old.status,
        to_stage=new.stage,
        to_status=new.status,
        reason=reason,
        run_id=old.run.id if old.run else None,
    )
    self.store.save_transition(new, entry)
logger.info(
    "task transition",
    extra={
        "task_id": new.id,
        "from_stage": ...,
        "to_status": new.status.value,
        "reason": reason,
        "attempt": new.attempt,
    },
)
```
`JournalEntry.run_id` already exists (models.py:210), fill it from the lease key (D-02). `tick_lock` (task_store.py:241-252) raises `LockHeldError`; CLI prints "tick skipped: lock held" and exits 0 (cli.py:263-270), keep that. Because the lock is held for the whole tick, commands that must run concurrently (`report`) do NOT take it (D-05); `answer`/`retry` use `_steer` and block briefly.

Order within one tick: ESTOP check (`STOP` file in tasks dir) -> reconcile running leases (health + poll) -> gate/PR-state checks -> `decide_dispatches` -> start. Write `last_tick_at` in a state file via `write_text_atomic`, not in task.yaml.

Crash window already acknowledged in the store: task.yaml written before journal line (task_store.py:282-283, 294-296; debt `2026-11-06-task-store-crash-windows`); D-01 lease-first adds one more intent write, so use `save_transition` for the lease save too (or a new `save_task` writing only task.yaml, since a lease save is not a state change; planner decides, must log).

### `task_store.py` edits (file-I/O)

Atomic write helper to reuse for `report.json`, `questions.md`, `answers.md`, `review.md`, `last_tick_at` (task_store.py:107-119):
```python
def write_text_atomic(target: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    ...
        tmp.replace(target)
        fsync_directory(target.parent)
```
`RUNS_DIR = "runs"` and `VERDICT_FILE` already exist (25-26); `read_latest_verdict` (211-218) walks `runs/*` sorted descending: the run dir naming `NN-<stage>` (D-04) must keep that sort order working. `read_artifacts` / `TaskArtifacts` (76-80, 329-335) is the pattern for adding consumed-artifact reads (`artifact_values` for D-08). Appending notes pattern: `append_brief_notes` (298-303) with `os.fsync`, copy for `answers.md`. Unknown paths: `_task_dir(task_id)` (309-321) is private; add public helpers on `TaskStore` instead of reaching in.

### `operations.py` edits (service)

**Analog:** `approve`/`hold`/`resume`/`cancel` one-liners (158-174) over `_steer`. Add:
```python
def answer(self, task_id: str, text: str) -> StateChange:
    return self._steer(task_id, lifecycle.Answer(), "operator answer", ...)


def retry(self, task_id: str) -> StateChange:
    return self._steer(task_id, lifecycle.Retry(), "operator retry")
```
`Answer` and `Retry` events already exist (lifecycle.py:82-89, 295-312). `answer --file` writes `answers.md` through a store method (copy `append_brief_notes`, and the `EmptyNotesError` guard at 161-163 for empty answer text). `_steer` takes `notes` only for brief; generalize narrowly or add a sibling parameter. `report` reads the store read-only: copy `show` (225-231) which calls `load_config()` then read methods, no lock. Stop/start: create/remove `STOP` file; no lifecycle event.

### `cli.py` edits (controller)

**Analog:** itself. Subparsers (cli.py:100-130) and `HANDLERS` (309-321):
```python
for name, help_text in (("approve", "..."), ("hold", "..."), ...):
    commands.add_parser(name, help=help_text).add_argument("task_id")
reject.add_argument("--notes", required=True, help="appended to brief.md")
```
Add `report <task_id> <stage> --file`, `answer <task_id> --file`, `retry <task_id>`, `stop`, `start`; handlers are `handle_x(operations, args) -> int` returning `print_state_change(...)` (273-278). `tick`: drop `required=True` on `--dry-run` (cli.py:108-113) and branch in `handle_tick` (263-270). Domain errors: `except (StoreError, InvalidInputError, IllegalTransitionError, AgentIDEError)` (348) -> add `CodeHostError` and `GitError` (clients/git.py:34). Report rejection message goes to stderr, exit `EXIT_OPERATION_ERROR` so the agent sees it and fixes in the same turn.

**Logging (OBS-02):** `LOG_FIELDS` allowlist (cli.py:30-51) drops any `extra` key not listed. Add new fields used by tick (e.g. `run_id` exists; add `lease_key`, `not_before`, `cost_usd`, `outcome` only if used). Logger convention (operations.py:28, 146-155): module `logger`, constant message, ids/status/attempt in `extra`, never raw payloads. OBS-02 test: copy `caplog` pattern from `tests/test_process.py` (assert secret absent from `vars(record)`).

Composition seam (cli.py:324-341): extend `main(argv, *, projects=...)` with keyword-only injectables for `AgentIDE`, `CodeHost`, `GitClient`, clock; defaults built from `os.environ` via `T3Client.from_environ`, `GitClient.from_environ` (git.py:61-68). `tests/factories.py:run_cli` (111-119) is the test seam to extend.

### `pr_body.md` + prompts (config, transform)

**Analog:** `prompts/implement.md` (`$name` placeholders, ends with the `code-factory report` call). Overridable via `<tasks_dir>/templates/` through `read_prompt` (pipeline.py:79-83), which already prefers `templates_dir`. Placeholder validation: reuse `prompt_messages` logic but allowed set for pr_body = consumed artifact names + `{"task","cost","attempts"}`; the `publish_pr` stage `consumes: [spec, verdict, verify_log]` (default_pipeline.yaml:59-61) must also include `implementation` for D-12 ("from spec + implementation"), a yaml edit plus test update. Name collisions: `RESERVED_NAMES` (pipeline.py:26).

### `default_pipeline.yaml` (D-10)

Move the `rebase` stage block (lines 55-57) before `verify_cmd` (40-43). `on_fail: implement` targets stay valid (`cross_stage_problems` only checks existence; debt `pipeline-checks-accept-forward-targets`). Update every test or doc naming the order: grep `verify_cmd` in `tests/test_pipeline.py`, `tests/test_dispatch.py`, `tests/test_lifecycle.py` (`FAILURES = {"verify_cmd": 1, ...}` line 44), `tests/test_lifecycle_command.py`, `docs/design/v0.md`. `_wip_capped_stage` (lifecycle.py:390-396) is order-sensitive: it returns the stage after the last gated stage before `publish_pr`; with the new order that becomes `implement` (still the first stage after `plan` gate), unchanged result; add a test.

### `tests/fakes.py` edits

**Analog:** `FakeAgentIDE` (fakes.py:72-136): dataclass, recorded `started`/`sent` frozen records, scripted `states: dict[str, deque[ThreadState]]`, one-shot `error` field raised by `_raise_scripted_error` (133-136). Mirror for any new fake (`FakeGit` if tick takes a git port; clients/git.py has no port, so the planner must decide: a small `Protocol` in `ports.py` per L23 guardrail, or inject `GitClient` and test against real tmp repos like `tests/test_git_client.py`). Helper `thread_state(...)` (29-48) builds scripted states for poll tests; `FAKE_NOW` (26) for clock.

### Tests (general)

- Table tests: `tests/test_lifecycle.py` `Case` dataclass + `done()` helper (61-77), `at(stage, status, **fields)` (80).
- Store setup: `tests/factories.py` `init_store(root)` (83-86), `seed_task` (89-100) (add `run=` via `make_task(run=RunLease(...))` already supported, line 42), `snapshot_store` (103-108) for "nothing written" assertions, `run_cli` (111-119).
- Crash windows: simulate by seeding a task with a lease having `sent_at=None` then calling tick with a `FakeAgentIDE` whose `states` show a changed vs unchanged `latest_run_id`.
- Architecture: `tests/test_architecture.py` `imported_modules` (26-33) + allowlist sets (9-18). Add `HEALTH_IMPORT_ALLOWLIST`. The AST stage/status guard (`NAME_EXEMPT_DIRS`, `STATUS_EXEMPT_FILES`, lines 20-21) applies to `stages/` and `tick.py`: no `"implement"`, `"queued"` literals there; use `StageKind`/`Status` enum members.
- Smoke: `tests/test_smoke_t3.py` (module `pytestmark = pytest.mark.smoke`, default `-m 'not smoke'`, pyproject.toml addopts); copy its docker/exec setup, bounded poll loop, and cleanup-in-`finally`.

### `pyproject.toml` contracts

Existing contracts at pyproject.toml:80-150. Edits:
- ARCH-02 (no subprocess/network) list (104-113): add `code_factory.health`; do NOT add `stages` or `tick` (command executor needs subprocess).
- "clients import no app layer" (126-139): already lists `code_factory.tick`; add `code_factory.stages`, `code_factory.health`.
- New forbidden contract: `source_modules = ["code_factory.stages"]`, `forbidden_modules = ["code_factory.task_store", "code_factory.lifecycle", "code_factory.cli", "code_factory.operations", "code_factory.tick"]`.
- New forbidden contract: `source_modules = ["code_factory.health"]`, forbidden `code_factory.lifecycle`, `code_factory.task_store`, `subprocess`, network modules.
- "core modules import neither clients nor process" (142-150): add `code_factory.health`.

## Shared Patterns

### Transition + journal + log (every state change)
**Source:** `src/code_factory/operations.py:176-223` (`_steer`). **Apply to:** every tick-applied event, `answer`, `retry`, `stop`. Shape: load pinned -> `lifecycle.transition` -> `JournalEntry(..., run_id=...)` -> `store.save_transition` -> `logger.info("task transition", extra={...})`; illegal transitions log `"transition refused"` then re-raise (186-196).

### Atomic file write
**Source:** `src/code_factory/task_store.py:107-119`. **Apply to:** `report.json`, `questions.md`, `answers.md`, `review.md`, lease saves, `last_tick_at`. Single runner writer for `task.yaml` (L03).

### Typed error to exit code
**Source:** `src/code_factory/cli.py:342-350`. **Apply to:** all new handlers; add `CodeHostError`, `GitError` to the caught tuple.

### Structured log with allowlisted fields
**Source:** `src/code_factory/cli.py:30-63` (`LOG_FIELDS`, `JsonLogFormatter`), logger usage `operations.py:28,146-155`. **Apply to:** tick, executors, health decisions. Any new `extra` key must be added to `LOG_FIELDS` or it is silently dropped. Never log prompts, bodies, tokens (redaction rule; `process.redact`).

### Typed expected outcomes vs exceptions
**Source:** `models.py:284-291` (`Clean`/`Conflict`), `ports.py` error hierarchy. **Apply to:** executor start/poll results (frozen dataclasses), `AgentIDEOutcomeUnknown` / `PrAlreadyExists` / `PushRejected` as the only exceptions the executors translate.

### Replay-safe lookup before create
**Source:** `ports.py:61-76` (`find_thread`, `find_pr`), `clients/git.py:81-83` (`rebase_in_progress`). **Apply to:** agent start, publish_pr, rebase start, command start (pid/exit files).

### Fake injection at composition boundary
**Source:** `cli.py:324-341` and `tests/factories.py:111-119`. **Apply to:** all new collaborators (clock, host, git, notifier-free in this phase).

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `stages/command.py` detached launch | executor | detached process, file-based poll | no `Popen`/session code in repo; `process.run` is blocking |
| `stages/registry.py` two-phase `start`/`poll` protocol | service | request-response | new abstraction; only dict-dispatch analogs |
| Token-count/cost boundary (D-13) | client | file-I/O parse | source unknown (researcher disabled); if absent, ship runs-count cap and file tech debt per D-13 |
| Backoff computation | utility | transform | config `BackoffConfig(base_seconds, max_seconds)` exists (models.py:165-167) but no use; exponential `min(max, base * 2**(n-1))`, put in `health.py` or lifecycle-adjacent pure fn |
| Git as injected port | port | request-response | `GitClient` has no Protocol/fake (`tests/test_git_client.py` uses real tmp repos); planner decides port vs concrete injection (L23: change a client only if caller needs it) |

## Planner Flags

- **Allowlist conflict:** `lifecycle.py` cannot import `datetime`, so `not_before` and `now` must be passed in by the caller as values (models `AwareDatetime` is fine).
- **LOG_FIELDS drop:** new log fields are silently dropped unless added in `cli.py:30-51`.
- **Name guard:** `stages/` and `tick.py` are not exempt from the stage-id/status AST guard (`NAME_EXEMPT_DIRS = {"clients"}`); the shipped prompt `implement.md` line 43 names the stage but prompts are text, not Python.
- **Task-file migration:** `RunLease`/`Task` additions must default so existing `task.yaml` still validates (`extra="forbid"` on missing-but-required would reject).
- **Debt to close in same commits:** `run-failed-redispatch-gap`, `stage-events-carry-no-run-id`, `t3-outcome-unknown-has-no-consumer` (move to `docs/tech_debt/resolved/`, flip status, INDEX row).
- **Pipeline order test fallout:** `FAILURES = {"verify_cmd": 1, "verify_review": 2}` in tests/test_lifecycle.py:44 and any `lifecycle dump` snapshot tests.

## Metadata

**Analog search scope:** `src/code_factory/` (all modules), `tests/` (factories, fakes, lifecycle, architecture), `pyproject.toml`, `docs/tech_debt/active/` listing
**Files scanned:** about 14 read (lifecycle, models, ports, reports, task_store, operations, cli, pipeline (partial), git client (partial), default_pipeline.yaml, implement.md, fakes, factories, test_architecture/test_lifecycle (partial))
**Pattern extraction date:** 2026-11-09
