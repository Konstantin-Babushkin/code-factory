# Phase 1: Lifecycle Rewrite - Pattern Map

**Mapped:** 2026-11-07
**Files analyzed:** 17 (9 modified, 8 new)
**Analogs found:** 15 / 17 (2 have no analog: `create_model` builder, default pipeline yaml and prompts)

No RESEARCH.md. File list comes from 01-CONTEXT.md (Integration Points, scope) and L18/L21.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/code_factory/models.py` (modify) | model | transform | itself (`FrozenModel`, `Task`, `FactoryConfig`) | exact |
| `src/code_factory/pipeline.py` (new: `PipelineSpec`, `StageSpec`, field specs) | model | transform | `models.py` config sections | role-match |
| `src/code_factory/pipeline_loader.py` (new: load, validate, placeholder check) | service | file-I/O + validation | `task_store.load_config` / `read_task` | role-match |
| `src/code_factory/report_schema.py` (new: `create_model` builder, built-ins `verify_log`, `rebase_result`) | utility | transform | none | no analog |
| `src/code_factory/default_pipeline.yaml` + `prompts/*.md` (new) | config | static data | none (config shape: `dump_yaml(FactoryConfig)`) | no analog |
| `src/code_factory/lifecycle.py` (rewrite) | service (pure core) | event-driven | itself (frozen slotted events, one handler per event, `match` + `assert_never`) | exact |
| `src/code_factory/operations.py` (modify) | service | request-response | itself (`_steer`, `add`, `plan_tick`) | exact |
| `src/code_factory/task_store.py` (modify: pin pipeline file, load it per task) | store | file-I/O | itself (`create_task`, `read_task`, `write_text_atomic`) | exact |
| `src/code_factory/cli.py` (modify + `lifecycle dump\|check`) | controller | request-response | itself (`build_parser`, `HANDLERS`, `handle_*`) | exact |
| `pyproject.toml` import-linter contracts (modify) | config | n/a | existing `[[tool.importlinter.contracts]]` | exact |
| `tests/test_architecture.py` (modify: AST no-names rule) | test | transform | itself (`imported_modules`, allowlist test) | exact |
| `tests/test_lifecycle.py` (rewrite) | test | table-driven | itself (`Case`, `build_cases`, `case()`) | exact |
| `tests/test_pipeline.py` / `tests/test_report_schema.py` (new) | test | validation | `tests/test_models.py` | role-match |
| `tests/test_dispatch.py`, `test_models.py`, `test_operator_commands.py`, `test_show_and_tick.py`, `test_cli.py` (modify) | test | mixed | themselves | exact |
| `tests/factories.py` (modify: `make_task`, `make_config`) | test util | n/a | itself | exact |
| `tests/test_cli.py` additions for `lifecycle dump\|check` | test | request-response | `run_cli` helper in same file | exact |
| `docs/architecture/*`, REQUIREMENTS.md re-map (doc) | doc | n/a | n/a | skip |

## Pattern Assignments

### `src/code_factory/models.py` (model, transform)

**Analog:** itself. Keep `FrozenModel`, `RunLease`, config sections, `JournalEntry` shape.

**Base class** (lines 8-9):
```python
class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
```

**Remove:** `TaskState`, `Stage`, `Gate`, `INVALID_RESUME_TARGETS`, `PARKED_STATES`, `default_stage_timeouts` (131-132), `Task.gate`, `FactoryConfig.gate_default`, `DebtFeederConfig.gate` (line 124).

**Re-key** (lines 73, 146, 148): `stage_attempts: dict[Stage, int]`, `stage_caps: dict[Stage, PositiveInt]`, `stage_timeout_minutes: dict[Stage, int]` become `dict[str, ...]` per D-04. Stage names are validated against the pinned pipeline, not in the model. `stage_timeout_minutes` default factory hardcodes `align/implement/verify` names, so default becomes `{}` with the timeout living in the pipeline or a code constant. Surface this to the user; do not invent a stage name in `models.py`.

**Cross-field validator pattern to keep for status (re-express `resume_status`)** (lines 84-90):
```python
@model_validator(mode="after")
def check_resume_state(self) -> Self:
    is_parked = self.state in PARKED_STATES
    has_resume_state = self.resume_state is not None
    if is_parked != has_resume_state or self.resume_state in INVALID_RESUME_TARGETS:
        raise ResumeStateError(self.state, self.resume_state)
    return self
```
Status enum (D-01) is the one place that may name statuses; `models.py` needs the `Status` StrEnum because `Task` carries it, which conflicts with D-01 "status names only in `lifecycle.py`" and with ARCH-01 (lifecycle imports only models). Decision for planner: `Status` StrEnum lives in `models.py` (the type) and the AST rule exempts `models.py`, or `Task.status` is `str` validated in `lifecycle`. Surface as a decision; do not decide silently.

**JournalEntry** (lines 154-159): `from_state/to_state: TaskState` become `(stage, status)` pairs or strings. `journal.jsonl` readers (`cli.show_as_text` line 182, `operations._steer` 166-172) key on these.

---

### `src/code_factory/pipeline.py` (model, transform) - new

**Analog:** `models.py` config sections (`TargetConfig`, `T3Config`, `BudgetConfig`).

Use `FrozenModel` (import from `code_factory.models`):
```python
class BackoffConfig(FrozenModel):
    base_seconds: int = 60
    max_seconds: int = 1800
```
Stage fields per L18: `name`, `kind`, `prompt`, `run`, `consumes`, `produces`, `gate: human|auto|none`, `gate_field`, `on_fail`, `on_reject`. `gate` is the only `human|auto|none` enum; define it as `Literal` or StrEnum in this module (not named in lifecycle status vocabulary). Use `Field(pattern=...)` for stage names like `Task.slug` (line 63): `Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)`.

**Module placement (Claude's discretion, ARCH-01):** `lifecycle` may import only `code_factory.models` (test allowlist `LIFECYCLE_IMPORT_ALLOWLIST`, tests/test_architecture.py lines 6-12; pyproject contract lines 92-96 forbids only cli/operations/task_store). `lifecycle` needs `PipelineSpec` to interpret. Cheapest: put the spec models in `models.py`, or add `code_factory.pipeline` to the allowlist AND keep it free of I/O. Widening is a decision to surface.

---

### `src/code_factory/pipeline_loader.py` (service, file-I/O + validation) - new

**Analog:** `task_store.load_config` (lines 199-209) and `read_task` (118-134). Same shape: read yaml, validate with pydantic, map each failure to a typed error with path and detail.

**Imports / yaml** (task_store.py line 11): `import yaml`, `from pydantic import ValidationError`.

**Core load+error pattern** (lines 199-209):
```python
try:
    raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    return FactoryConfig.model_validate(raw)
except yaml.YAMLError as error:
    raise ConfigError(path, f"not valid YAML: {error}") from error
except ValidationError as error:
    raise ConfigError(path, f"invalid config: {error}") from error
```

**Readable validation messages** (read_task, lines 126-131):
```python
except ValidationError as error:
    problems = "; ".join(
        f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
        for problem in error.errors()
    )
    raise TaskUnreadableError(task_dir, f"{TASK_FILE} is invalid: {problems}") from error
```
Reuse this formatter for `lifecycle check` output; `check` should collect problems, not stop at first.

**Error classes** (task_store.py 29-62): subclass `StoreError`-like base with `(path, detail)` ctor. cli `main` catches `(StoreError, InvalidInputError, IllegalTransitionError)` (cli line 275), so a new `PipelineError` must be added there or subclass `StoreError`. Error from this module must not import `task_store` if `task_store` imports the loader (avoid cycle).

**Placeholder check:** use `string.Template(text).get_identifiers()` (stdlib, L14), compare against `consumes` plus `{produces_schema, feedback, task}`. Cross-checks per L18: `consumes` names produced by an earlier stage or `brief`; `gate_field` declared by a consumed/produced schema; `on_fail`/`on_reject` name an existing stage; unique names.

**Default location:** shipped yaml read via `importlib.resources.files("code_factory")` (uv_build packages all files under the module dir; `pyproject.toml` line 20 `build-backend = "uv_build"`). Verify prompts ship in the wheel with a test.

---

### `src/code_factory/report_schema.py` (utility, transform) - new

**No analog.** Use `pydantic.create_model` per L18 (no new dependency, L15). Base class `StageReport` with `outcome: Literal["ok","fail","needs_human","questions"]`, `model_config = ConfigDict(frozen=True, extra="forbid")` to match `FrozenModel`. Map type names `str,int,float,bool,enum,list[str],path` to annotations via a closed dict (mypy strict with `disallow_any_explicit`: type the dict as `dict[str, type]` or build annotations with explicit `object`; check what mypy accepts, since `create_model(**fields)` takes `tuple[type, FieldInfo]`). Built-ins `verify_log`, `rebase_result` as plain `FrozenModel` subclasses in the same file.

Test via parametrized table like `tests/test_models.py` (see below).

---

### `src/code_factory/default_pipeline.yaml` + `prompts/*.md` - new

**No analog.** Stages per L18: discuss (gate), plan (gate), implement, verify_cmd, verify_review, rebase, review (`publish_pr`, gate). Yaml dump style from `task_store.dump_yaml` (line 85): `yaml.safe_dump(..., sort_keys=False, allow_unicode=True)`. Write real minimal prompts (CONTEXT discretion), `string.Template` placeholders only from the allowed set. Self-check: the shipped default must pass `lifecycle check`; add a test that loads it.

---

### `src/code_factory/lifecycle.py` (service, pure event-driven) - rewrite

**Analog:** itself (472 lines). Keep style, collapse 20 stage events into `StageDone`.

**Event style** (lines 22-31, 135-158): frozen slotted dataclasses, `type Event = A | B | ...`.
```python
@dataclass(frozen=True, slots=True)
class Approve:
    pass


@dataclass(frozen=True, slots=True)
class RunFailed:
    error: str
    max_attempts: int
```
New: `Dispatch(run)`, `StageDone(outcome, ...)`, plus operator events `Approve`, `Reject`, `Hold`, `Resume`, `Cancel`, `Answer`, `Retry` (keep names; callers in `operations.py` already use `lifecycle.Approve()` etc.). `Reject` loses `needs_respec`; `on_reject` from the pipeline replaces it (L16 D-03). `RunFailed` and `BudgetExceeded` can stay as stage-agnostic events or fold into `StageDone(fail)`; keep `BudgetExceeded` (always `failed`).

**Error + helper pattern** (lines 166-189):
```python
class IllegalTransitionError(Exception):
    def __init__(self, state: TaskState, event: Event) -> None:
        super().__init__(f"illegal transition: {state} + {event_kind(event)}")
        self.state = state
        self.event = event


def _illegal(task: Task, event: Event) -> NoReturn:
    raise IllegalTransitionError(task.state, event)


def _with(task: Task, state: TaskState, **changes: object) -> Task:
    return Task.model_validate({**task.model_dump(), "state": state, **changes})
```
`_with` revalidates every result through the model (keep; tests rely on it). `event_kind` (161-163) CamelCase to snake_case, keep: used in logs and tests.

**Dispatcher** (lines 348-395): `match event:` with one `case X(): return _handler(task, event)` per event, ending `case _: assert_never(event)`. Keep.

**Handler pattern**: guard clause then act (lines 222-225):
```python
def _approve(task: Task, event: Approve) -> Task:
    if task.state is not TaskState.AWAITING_APPROVAL:
        _illegal(task, event)
    return _with(task, TaskState.APPROVED)
```
New `_approve` guard becomes `status is WAITING`; next stage found via pipeline index.

**Retry/cap pattern for D-03** (lines 252-258, 303-308):
```python
has_attempts_left = task.stage_attempts.get(Stage.IMPLEMENT, 0) < event.max_attempts
if has_attempts_left:
    return _enter(task, TaskState.IMPLEMENTING, Stage.IMPLEMENT, last_error=event.error)
return _with(task, TaskState.FAILED, last_error=event.error, run=None)
```
`_enter` (181-189) increments `stage_attempts[stage]`; keep with `stage: str`.

**Park/resume** (lines 261-264, 317-332): hold stores `resume_state=task.state`; answer/resume restore it via `_prior_state` (192-195) raising `ResumeStateError`. Re-express on `(stage, status)`.

**Dispatch decisions** (lines 398-472): `DecisionReason` StrEnum, `DispatchDecision(task_id, stage, reason)`, `decide_dispatches`, `_slot_reason`. Rewrite: `CANDIDATE_STAGES`/`RUNNING_STAGES` maps (416-421) vanish; candidate = `status queued` (stage = pipeline first stage) or task whose current stage is ready (decide with planner); running count keyed by `task.stage`; WIP cap (line 465, hardcodes `Stage.IMPLEMENT`) must derive "waiting at human gate of final stage" from the pipeline (L18: nothing outside lifecycle names a stage; rule is about the WIP cap reading "waiting at a human gate of kind X"). Sort key (line 442) unchanged. `DispatchDecision.stage: str | None`.

**Constraints:** imports stay within the allowlist (`dataclasses, enum, typing, collections.abc, code_factory.models` - tests/test_architecture.py 6-12). ARCH-02 forbids subprocess/socket/etc. (pyproject 98-116).

---

### `src/code_factory/operations.py` (service, request-response) - modify

**Analog:** itself.

`add` (lines 91-126): drop `gate` param (line 96) and `gate=gate or config.gate_default` (111); `state=TaskState.QUEUED` (112) and journal `to_state=TaskState.QUEUED` (102) become `(stage None, status QUEUED)`. `operations.py` currently names `TaskState.QUEUED`, which the AST rule must forbid (D-01/L18); add a lifecycle factory, e.g. `lifecycle.new_task_fields()` or `lifecycle.initial(...)`, so `operations` never names a status. Also pin the pipeline here: resolve (override from `config` else shipped default), then pass it to `store.create_task` (D-05).

`_steer` (146-187) is the model for all operator commands; keep the structure: `load_config` -> `with tick_lock()` -> `load_task` -> `lifecycle.transition` -> log on `IllegalTransitionError` and re-raise -> `JournalEntry` -> `save_transition` -> `logger.info`:
```python
with self.store.tick_lock():
    old = self.store.load_task(task_id)
    try:
        new = lifecycle.transition(old, event)
    except lifecycle.IllegalTransitionError:
        logger.warning("transition refused", extra={...})
        raise
```
`transition` now needs the task's pinned pipeline: `store.load_pipeline(task_id)` inside the lock; pass as an argument (keep `lifecycle` pure; signature `transition(task, event, pipeline)`).

`reject` (131-135): drop `needs_respec`, remove `--respec` from cli (line 97). `StateChange.from_state` and the `from_state=` log extras become stage+status.

`plan_tick` (208-225): `decision.stage.value` (220) becomes plain `str`. Needs pinned pipeline per task for WIP-cap; pass a mapping loaded alongside `load_tasks`.

Add `Operations.lifecycle_dump()`/`lifecycle_check(path)` or have cli call the loader directly (no store needed; see cli below).

---

### `src/code_factory/task_store.py` (store, file-I/O) - modify

**Analog:** itself. Add a pinned-pipeline file next to `task.yaml`.

Atomic write (lines 96, 219-232): `create_task` makes the dir, writes brief and `task.yaml` via `write_text_atomic(task_dir / TASK_FILE, dump_yaml(task))`. Add `PIPELINE_FILE = "pipeline.yaml"` constant beside `TASK_FILE` (line 17) and write it the same way inside `create_task`'s try block, rolling back with the existing failure path (read lines 219-232 before editing for the cleanup branch). `load_pipeline(task_id)` reuses the loader.

Per-task load errors (D-06): old `state:` files already fail through `read_task` -> `Task.model_validate` -> `extra="forbid"` -> `TaskUnreadableError` with `"task.yaml is invalid: state: Extra inputs are not permitted"`. No new code; add a test that asserts that message appears as a `TaskLoadError` in `load_tasks`.

`load_config` (199-209): `FactoryConfig` gains `lifecycle: list[StageSpec] | None`; validation of pipeline stays in the loader.

---

### `src/code_factory/cli.py` (controller, request-response) - modify

**Analog:** itself.

Parser style (lines 57-100): `commands.add_parser(name, help=...)`. `lifecycle` uses nested subparsers:
```python
lifecycle = commands.add_parser("lifecycle", help="inspect or validate the stage pipeline")
sub = lifecycle.add_subparsers(dest="lifecycle_command", required=True)
sub.add_parser("dump", help="print the shipped default pipeline")
check = sub.add_parser("check", help="validate a pipeline override")
check.add_argument("path", type=Path, nargs="?")  # default: factory.yaml in the store
```
Handler registry (lines 248-259) is `HANDLERS: dict[str, Callable[[Operations, argparse.Namespace], int]]`; `main` (262-277) requires a tasks dir before dispatch (lines 266-271), but `lifecycle dump` needs no store. Handle `lifecycle` before the tasks-dir check, or make `check` default to the store config only when no path is given. Exit codes `EXIT_OK/EXIT_OPERATION_ERROR/EXIT_USAGE_ERROR` (24-26).

Edits: remove `--gate` (line 69) and `Gate` import (11); `handle_add` (124-125) drops `gate=`, prints `f"{task.id} {task.state} ..."` (new status/stage fields); `status_as_json` (129-151) lines 138-140: remove `gate`, `state`, `resume_state`; emit `stage`, `status`, `resume_*`; `status_as_text` (156) and `show_as_text` (182) use `entry.from_state/to_state`; `tick_as_lines` (200-210) uses `d.stage` (now `str`); `print_state_change` (224) uses `change.from_state`. `--respec` removal (97-99). `tick --dry-run` help (83) unchanged. `LOG_FIELDS` (27) holds `from_state`, `to_state`; update to match new journal/log extras.

Error catch (275): add pipeline error type.

---

### `pyproject.toml` import-linter (config) - modify

**Analog:** contracts at lines 92-96, 134-138. Copy shape:
```toml
[[tool.importlinter.contracts]]
name = "lifecycle imports no code_factory module but models (ARCH-01)"
type = "forbidden"
source_modules = ["code_factory.lifecycle"]
forbidden_modules = ["code_factory.cli", "code_factory.operations", "code_factory.task_store"]
```
Add new modules (pipeline, loader, report_schema) to ARCH-02 `source_modules` (lines 99-105) for the pure ones; loader does file I/O but not subprocess/network, so it may be listed. Forbid `lifecycle` -> loader/report_schema if lifecycle only takes spec models. Contract names must not duplicate.

---

### `tests/test_architecture.py` (test, transform) - AST rule

**Analog:** itself, `imported_modules` (lines 15-22) and tests at 25-35.
```python
def imported_modules(source: str) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add("." * node.level + (node.module or ""))
    return modules
```
New test: walk every `src/code_factory/**/*.py` except `lifecycle.py` (and the models exemption if `Status` lives there, see models section); collect `ast.Constant` string values and `ast.Attribute` names (`TaskState.X`/`Status.X`); fail if any equals a status value (`queued, running, waiting, blocked, failed, held, done, cancelled`) or a stage name from the shipped default pipeline. Beware false positives: `"done"`, `"failed"` as log text. Scope to string constants that are exact matches and to `Status`/`Stage` attribute accesses; allow-list known display strings explicitly rather than loosening. Add a self-test beside line 32-35, using inline source strings that must be caught (mirrors `test_import_scan_catches_nested_relative_and_package_imports`). Existing allowlist (6-12) updates if the contract widens.

---

### `tests/test_lifecycle.py` (test, table-driven) - rewrite

**Analog:** itself. Keep harness (lines 31-77): `Case` dataclass, `at()`, `case()`, `entered()`, `build_cases()` list, parametrized via `ids`. Reusable patterns from the tail: `test_transition_does_not_mutate_input` (462), `test_result_is_validated` (471), `test_every_table_row_is_in_legal_set` (478), `test_legal_set_covers_every_event_kind` (482), `test_illegal_pairs_raise` (491), `test_event_kind_is_snake_case` (525), and the corrupt-resume test:
```python
corrupt = Task.model_construct(**{**at(S.QUEUED).model_dump(), "state": S.HELD})
with pytest.raises(ResumeStateError):
    transition(corrupt, Resume())
```
Case helper:
```python
def case(case_id: str, task: Task, event: Event, to: TaskState, **fields: object) -> Case:
    expected = task.model_copy(update={"state": to, **fields})
    return Case(case_id, task, event, expected)
```
New table: run against the default pipeline plus a tiny 2-stage pipeline fixture (proves the interpreter is generic: SC "any valid pipeline"). Do not port the old 498-case matrix; generate legal/illegal sets from `Status x Event` as `test_illegal_pairs_raise` does.

---

### `tests/test_pipeline.py`, `tests/test_report_schema.py` (test, validation) - new

**Analog:** `tests/test_models.py` (parametrized model validation; read before writing, not re-read here). Pattern: table of `(label, yaml/dict, expected error substring)` and `pytest.raises(PipelineError, match=...)`. Cases from L18: unknown `consumes`, bad `gate_field`, unknown placeholder, unknown `on_fail`, duplicate stage names, `gate: auto` without `gate_field`, shipped default loads clean.

### `tests/factories.py` (test util) - modify

**Analog:** itself (lines 25-74). `make_task(state=...)`, `gate=`, `stage_attempts: dict[Stage,int]`, `make_config(gate_default=..., stage_caps: dict[Stage,int])` all rewrite to `(stage, status)` and `dict[str,int]`. Keep helper names used across tests: `make_task`, `make_config`, `init_store`, `seed_task` (83-85, journal entry `reason="seeded"`), `snapshot_store`, `run_cli`. `seed_task` must also write the pinned pipeline now (call through `store.create_task`). Note `run_cli` is duplicated in `tests/test_cli.py` (lines 13-19); reuse from factories for new tests.

### Remaining test files

`test_dispatch.py` (`decide_dispatches` tables), `test_operator_commands.py`, `test_show_and_tick.py`, `test_cli.py`, `test_models.py`: mechanical updates of enum usage; keep their structure. `test_cli.py` `init_store(capsys, store)` helper (lines 22-30) is the pattern for `lifecycle dump|check` CLI tests: `run_cli(capsys, "lifecycle", "dump")` returns `(code, out, err)`; assert `dump` output round-trips through the loader (`yaml.safe_load` then validate).

## Shared Patterns

### Frozen pydantic with extra forbid
**Source:** `src/code_factory/models.py` lines 8-9. **Apply to:** all new spec/report models.

### yaml read, pydantic validate, typed error
**Source:** `src/code_factory/task_store.py` lines 118-134, 199-209. **Apply to:** pipeline loader, pinned pipeline read, `lifecycle check`.

### Atomic file write
**Source:** `task_store.write_text_atomic` (line 96) and `dump_yaml` (84-85). **Apply to:** pinned `pipeline.yaml` in `create_task`.

### Operator command transaction with logging
**Source:** `operations.py` `_steer` lines 146-187 (lock, load, transition, journal, save, structured log with `extra`). **Apply to:** every operator command, `add`.

### Structured log fields
**Source:** `cli.py` line 27 `LOG_FIELDS`, `operations.py` lines 117-125. Extend fields (`stage`, `status`) when `from_state/to_state` change.

### Pure-core import limits
**Source:** `tests/test_architecture.py` 6-12 and pyproject lines 92-116, 134-138. **Apply to:** `lifecycle.py`, spec models.

### Error classes carrying context
**Source:** `task_store.py` 29-62 (`super().__init__(f"...")` plus attributes). **Apply to:** `PipelineError` family.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `report_schema.py` (`create_model`) | utility | transform | no dynamic model construction exists; follow L18 and pydantic docs; mypy strict + `disallow_any_explicit` needs care |
| `default_pipeline.yaml`, `prompts/*` | config | static | no packaged data files exist; verify uv_build ships them |

## Open Decisions to Surface (not decided here)

1. Where `Status` enum and `PipelineSpec` live given ARCH-01 (lifecycle imports only models) and D-01 (status names only in lifecycle). Smallest: both in `models.py`, AST rule exempts `models.py`'s enum definition.
2. `FactoryConfig.stage_timeout_minutes` default names stages (`models.py` 131-132); needs a pipeline-side or empty default.
3. `lifecycle.transition` signature gains a `pipeline` argument; callers load the pinned pipeline.
4. `operations.add` names `TaskState.QUEUED` today; needs a lifecycle-provided constructor to satisfy the AST rule.

## Metadata

**Analog search scope:** `src/code_factory/`, `tests/`, `pyproject.toml`, `docs/architecture/decision_log.md` (L18, L21)
**Files scanned:** 17
**Pattern extraction date:** 2026-11-07
