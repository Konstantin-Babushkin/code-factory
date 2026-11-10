# Phase 5: Dogfood - Pattern Map

**Mapped:** 2026-11-10
**Files analyzed:** 27 new/modified
**Analogs found:** 25 / 27

## Source markers

- **[WT]** = excerpt read from this worktree (branch agent/phase5-measure, HEAD e3ed58e).
- **[main]** = excerpt from `git show main:<path>` (Phase 4 plans 04-01, 04-02 landed there only). Line numbers are those of the main version.
- **[04-0N-PLAN]** = intended shape from a Phase 4 plan that is not executed yet. Not code; do not copy as if it exists. Re-check at plan time (CONTEXT says so).
- The worktree must be rebased onto main before executing Phase 5 (cli.py, models.py, tick.py, lifecycle.py, task_store.py, `watchdog*.py`, `alerts.py`, `process.py` differ).

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/code_factory/default_pipeline.yaml` (rename + `acceptance_run`) | config (pipeline data) | transform | itself, `verify_review` stage block [WT] | exact |
| `src/code_factory/prompts/ai_review.md` (rename of `verify_review.md`) | prompt | request-response | `prompts/verify_review.md` [WT] | exact |
| `src/code_factory/prompts/acceptance_run.md` (new) | prompt | request-response | `prompts/verify_review.md` + `prompts/implement.md` [WT] | role-match |
| `src/code_factory/prompts/pr_body.md` (add `$acceptance_report`) | prompt (template) | transform | itself [WT] | exact |
| `src/code_factory/prompts/discuss.md` (acceptance_checks steps + expected) | prompt | request-response | itself | exact |
| `src/code_factory/models.py` (`JournalEntry` fields, `FailureKind` enum, `StatsConfig`, `FactoryConfig.stats`) | model | CRUD (typed record) | `JournalEntry`, `BackoffConfig`, `DebtFeederConfig` [main] | exact |
| `src/code_factory/stages/agent.py` (+ `StageSpec` flag for fresh write-access session) | executor | event-driven (thread start/poll) | `_start_verifier` / `verifier_agent` [WT] | role-match |
| `src/code_factory/tick.py` (`_commit` writes the new facts) | service (single writer) | event-driven | `Tick._commit` [main] | exact |
| `src/code_factory/clients/git.py` + `ports.py` (diffstat read) | client + port | request-response | `fetch_base`, `commit_leftovers`, `_run` [WT] | role-match |
| `src/code_factory/scoring.py` (new: `RunScore`, `TaskOutcome`, pure) | utility (pure derive) | transform | `watchdog_checks.py` [main], `health.py` [WT] | role-match |
| `src/code_factory/stats.py` (new: aggregation, flag rule) | utility (pure aggregate) | transform/batch | `watchdog_checks.py` [main] | role-match |
| `src/code_factory/operations.py` (`stats`, `export` methods) | service | batch read | `Operations.show`, `Operations.status` [WT] | exact |
| `src/code_factory/task_store.py` (read all journals, export dir write) | store | file-I/O | `read_artifacts`, `read_journal`, `write_text_atomic`, `load_tasks` [WT] | exact |
| `src/code_factory/cli.py` (`stats`, `export` commands, `--json`) | controller (CLI) | request-response | `status` parser + `handle_status` + `status_as_json` [main] | exact |
| `pyproject.toml` (import-linter contracts for `scoring`, `stats`) | config | n/a | contracts for `watchdog_checks`, `health` [main] | exact |
| `tests/test_scoring.py`, `tests/test_stats.py` (new) | test | transform | `tests/test_watchdog_checks.py` [main] | exact |
| `tests/test_architecture.py` (stage count 7 -> 8, rename strings) | test | n/a | itself [WT] | exact |
| `tests/test_models.py` (new journal fields) | test | n/a | `test_journal_entry_*` [WT] | exact |
| `tests/test_cli.py` / `tests/test_stats_command.py`, `tests/test_export_command.py` (new) | test | request-response | `tests/test_lifecycle_command.py`, `tests/test_report_command.py` [WT] | role-match |
| Renamed-stage fixes in `tests/test_pipeline.py`, `test_lifecycle_command.py`, `test_dispatch.py`, `test_operator_commands.py`, `test_tick_reconcile.py`, `test_tick_crash.py`, `test_smoke_tick.py` | test | n/a | same files | exact |
| `tests/test_tech_debt_labels.py` (new, strict gate over `docs/tech_debt/active/**`) | test | file-I/O | `scan_package` in `tests/test_architecture.py` [WT] | partial |
| `docs/tech_debt/TEMPLATE.md`, `AGENTS.md` (debt rule), `docs/tech_debt/active/*.md` (Effort backfill) | docs/template | n/a | `TEMPLATE.md` [WT]; 04-03-PLAN adds `Effort:` | exact |
| `infra/factory/Dockerfile`, `Makefile` (`factory.build REF=`), `infra/factory/compose.yaml` | config (infra) | batch (image build) | Dockerfile pins, `factory.build` target [WT] | role-match |
| `docs/guides/factory-container.md` (pin update/rollback sequence) | docs | n/a | existing sections of the guide | role-match |
| `docs/architecture/decision_log.md` (L27), `docs/design/v0.md` s8/s9/s13, `overview.md`, `workflow.md` | docs | n/a | L26 entry plan in 04-05-PLAN | role-match |
| `factory.yaml` dogfood: `debt_feeder.prefer: effort`, `stats.flag_after` | config | n/a | `DebtFeederConfig` [04-03-PLAN] | exact |
| Runner sha embedding (D-03) | utility/config | file-I/O | no analog | none |
| Export fixture writer (`<tasks_dir>/fixtures/<task-id>/`) | store | file-I/O | `write_text_atomic` [WT] only | partial |

## Pattern Assignments

### `src/code_factory/default_pipeline.yaml` (config, transform)

**Analog:** itself [WT] lines 43-61. The stage ids appear only here (AST guard in `tests/test_architecture.py`), so rename and the new stage need no lifecycle code.

Current blocks to rename and extend:

```yaml
  - name: verify_cmd            # -> run_checks
    kind: command
    produces: {name: verify_log}
    on_fail: implement
  - name: verify_review         # -> ai_review, prompt: ai_review.md
    kind: agent
    prompt: verify_review.md
    verifier: true
    consumes: [spec, implementation, verify_log]
    produces:
      name: verdict
      fields:
        goal_met: {type: bool}
        checks_run: {type: "list[str]"}
        issues: {type: "list[str]", required: false, default: []}
    on_fail: implement
  - name: review                # -> human_review
    kind: publish_pr
    consumes: [spec, implementation, verify_log, verdict]   # add acceptance_report
    gate: human
    on_reject: implement
```

New `acceptance_run` goes between `ai_review` and `human_review`: `kind: agent`, `prompt: acceptance_run.md`, `consumes: [spec, implementation, verify_log, verdict]`, `produces: {name: acceptance_report, fields: ...}`, `on_fail: implement`, no gate. Field types allowed: `str`, `int`, `float`, `bool`, `list[str]`, `path`, `enum` (see `FIELD_ANNOTATIONS`, `reports.py` [WT] 12-19). There is no list-of-objects type, so a per-case record (case, command, expected, observed, pass/fail) must be `list[str]` entries or a schema type extension; planner decides (D-09a). `report_model_name` yields `AcceptanceRunReport` from the stage name, not the artifact name (`reports.py` 80-81).

The yaml file's header comment (lines 1-5) stays; `lifecycle check` output string is asserted in `tests/test_lifecycle_command.py` `DEFAULT_NAMES`.

---

### `src/code_factory/prompts/acceptance_run.md` (prompt, request-response)

**Analog:** `prompts/verify_review.md` [WT] (sections: role line, `$spec`, `$implementation`, `$verify_log`, `$feedback`, "What to do", `$produces_schema`, "Outcome") and `render.render_stage_message` which appends the `report_contract`.

Copy the skeleton, header style `# Stage: <name> (task $task)`:

```markdown
# Stage: verify_review (task $task)
...
## Feedback from the previous run

This section is empty on the first run. If it has text, an earlier review found
problems; check that they are fixed.

$feedback

## Artifact

Write a JSON file matching this schema:

$produces_schema

## Outcome

- `ok`: ...
- `fail`: ...
- `needs_human`: ...
- `questions`: ...
```

Only variables that appear in the stage's `consumes` plus `task`, `feedback`, `produces_schema` are substituted (`render.py` [WT] 40-46: `Template.substitute` raises `KeyError` on any other name, surfaced as `StageSetupError`). Do not use `$acceptance_report` in this prompt. Contrast with the verifier: this prompt grants execution and write access (D-10), and states the D-09 rules (pass needs an observed result, never code reading; unreproducible = fail).

Rename `verify_review.md` to `ai_review.md` with `git mv`; change header to `# Stage: ai_review`. Body stays read-only/judge-only (D-10). Prompt files are pinned per task from `prompts/` at task creation, and `test_pipeline.py` loops over prompt names (line 58).

---

### `src/code_factory/prompts/pr_body.md` (template, transform)

**Analog:** itself [WT]. Add a section fed by the `acceptance_report` artifact:

```markdown
## Reviewer verdict (the verifier's opinion, not proof)

$verdict
```

`render_pr_body` (`render.py` 55-64) spreads `inputs.artifacts` into the template values, so `$acceptance_report` works once `human_review.consumes` lists `acceptance_report`. `tests/test_pipeline.py` lines 568-612 assert on the template text and pinned copies, and a user override template lacking the new variable must still render (Template.substitute ignores unused values, so only a template that names a missing artifact fails).

---

### `src/code_factory/models.py` (model, typed record)

**Analog:** `JournalEntry` [main] 306-315 and the config models.

Existing record to extend with optional fields (keeps old journal lines readable; `extra="forbid"` on `FrozenModel` means old readers cannot read new lines, which is fine, the runner is both writer and reader):

```python
class JournalEntry(FrozenModel):
    at: AwareDatetime
    from_stage: StageName | None
    from_status: Status | None
    to_stage: StageName | None
    to_status: Status
    reason: str
    run_id: str | None = None
    cost_usd: float | None = None
```

Add: `failure: FailureKind | None = None`, `diff: DiffStat | None = None`, `runner_sha: str | None = None`, `models: list[str] = []` (names are planner's; D-12 to D-15). Enum pattern to copy (`models.py` [main] 16-25):

```python
class Outcome(StrEnum):
    OK = "ok"
    FAIL = "fail"
    NEEDS_HUMAN = "needs_human"
    QUESTIONS = "questions"
```

Closed `FailureKind(StrEnum)` members from D-13: `checks_failed`, `review_rejected`, `acceptance_failed`, `human_rejected`, `stalled`, `conflict`, `setup_failed`, `budget_exceeded`. `DiffStat(FrozenModel)` with `files: int = Field(ge=0)`, `added`, `removed`.

Config block pattern (`models.py` [main] 199-221, 279-299):

```python
class BackoffConfig(FrozenModel):
    base_seconds: int = 60
    max_seconds: int = 1800


class DebtFeederConfig(FrozenModel):
    enabled: bool
    source_glob: str


class FactoryConfig(FrozenModel):
    ...
    backoff: BackoffConfig = Field(default_factory=BackoffConfig)
    budget_usd: BudgetConfig = Field(default_factory=BudgetConfig)
```

Add `class StatsConfig(FrozenModel): flag_after: PositiveInt = 3` and `stats: StatsConfig = Field(default_factory=StatsConfig)` on `FactoryConfig`. Stage names are free strings (`StageName`), so a `stage` + `FailureKind` pair needs no stage-enum change; the stage-id AST guard forbids the literals `"run_checks"`, `"ai_review"` etc. in any `src/code_factory/**/*.py` outside `clients/` (mapping failure kinds to stages must come from the pipeline or event type, not string compare on stage ids). `D-04/Phase 4` `DebtFeederConfig.prefer` is **[04-03-PLAN]** only: `prefer: DebtPreference = SEVERITY` with `DebtPreference.EFFORT = "effort"`.

Tests: copy `tests/test_models.py` [WT] 249-285 (round trip, defaults for old line without new keys, naive timestamp rejected).

---

### `src/code_factory/tick.py` `_commit` (service, event-driven; the one writer)

**Analog:** `Tick._commit` [main] 853-884.

```python
    def _commit(self, task: Task, new: Task, event: lifecycle.Event, reason: str) -> Task:
        lease = task.run or new.run
        entry = JournalEntry(
            at=self.now(),
            from_stage=task.stage,
            from_status=task.status,
            to_stage=new.stage,
            to_status=new.status,
            reason=reason,
            run_id=lease.id if lease else None,
            cost_usd=event_cost(event),
        )
        self.store.save_transition(new, entry)
        logger.info("task transition", extra={ ... "cost_usd": entry.cost_usd, ... })
        return new
```

Callers pass `reason` and an `Event`; callers `_apply_finished` (778-797), `_apply_failure` (819-841), `_fail_over_budget` (407-424), `_check_publish_gate` (481), `_fail_setup` (620) build the event. The typed failure kind is best derived by a pure function of `(event, stage spec/kind, outcome)` next to `event_cost` / `pr_reason` (module-level pure helpers at tick.py [WT] 200-230), then passed to `_commit` as a new keyword so all callers go through the one writer. Capture points (planner's choice, D-15):

- `models`: `TokenUsage.model` from `self.usage.usage_for(...)` in `_run_cost` [WT] 383-405 already has the list; today only the sum survives (`run_cost_usd(usages, config.prices)`), so return the model set alongside the cost. Verifier runs have only `config.verifier` (`usage.run_provider` [WT] 46-48).
- `diff`: before cleanup in `_clean_up` [WT] 484, or at the `human_review` publish step; the worktree is gone after finish and no diffstat code exists.
- `runner_sha`: a constant read once (see "No Analog Found").

Log pattern: add the new fields to the `extra=` dict of the `task transition` log line and to `LOG_FIELDS` in `cli.py` [main] line ~48-70 (the JSON formatter only emits listed fields). Do not log raw payloads.

Tests: `tests/test_tick_reconcile.py`, `tests/test_tick_crash.py` [WT] use `rig.seed("<stage>", ...)` with stage ids as strings; rename to the new ids and assert the new journal fields via `store.read_journal`.

---

### `src/code_factory/stages/agent.py` (executor, event-driven) for D-10

**Analog:** the verifier path [WT] 59-80, 159-193.

Key facts the planner needs (D-10 is "unverified, planner checks"):

- `StageSpec.verifier: bool` (`models.py` [WT] line 90) drives everything: `prepare` (97-102) requires `verifier_agent(ctx)`, which raises `StageSetupError` if the verifier is the same provider/model as `t3`:

```python
    if implementer is not None and (implementer.provider, implementer.model) == (
        verifier.provider,
        verifier.model,
    ):
        raise StageSetupError(... "the verifier must run on a different provider or model")
```

- `_start_verifier` starts a fresh thread on branch `f"{task.branch}-{run.run_dir}"` with `worktree_base=ctx.task.branch`, which is a side worktree, not the task worktree. D-10 wants "same worktree and branch with write access, fresh session, implementer provider". That is neither of the two existing paths (`_start_first_turn`/`send_turn` reuse the implementer thread). So expect a new stage flag (for example `fresh_session: bool`) and a third branch in `start`/`poll`, plus `run_provider` (`usage.py` [WT] 46) selecting `config.t3` for it. Reuse `ThreadSpec(title=, worktree_base=, branch=, agent=)` and `AgentChoice(config.t3.provider, config.t3.model)` from `thread_spec` (agent.py 49-56). Whether `t3 thread start` can attach an existing worktree with write access must be checked against `clients/t3.py` and `tests/fixtures/t3/` before planning; `docs` say verifier sandbox is read-only (v0 s8).
- A new `StageSpec` field is validated in `pipeline.py`; check the existing verifier validation there and in `tests/test_pipeline.py` line 627 (`test_only_verify_review_is_a_verifier_in_the_default_pipeline`, rename to `ai_review`).

The stage executor package may import neither store, lifecycle, nor clients (pyproject contract "stages import no store...").

---

### `src/code_factory/clients/git.py` + `ports.py` (client, request-response) for diffstat

**Analog:** `commit_leftovers` and `_run` [WT] 142-157, 270-283; `SourceControl` protocol [WT] `ports.py` 109-124.

```python
def commit_leftovers(self, worktree: Path, message: str) -> bool:
    status = self._run("status", worktree, ["status", "--porcelain"])
    if status.returncode != 0:
        raise self._failure("status", status)
    ...


def _run(self, operation: str, path: Path, args: Sequence[str]) -> ProcessResult:
    try:
        return run(
            (*self._argv_prefix, "-C", str(path), *args),
            cwd=None,
            env=self._env,
            timeout=self._timeout_seconds,
        )
    except ProcessError as error:
        raise _error(operation, redact(str(error), self._secrets)) from None
```

Add `diff_stat(self, worktree: Path, base_sha: str) -> DiffStat` doing `git diff --numstat <base_sha>...HEAD`, parsing into the typed model inside the client (vendor/CLI output stops at the client; CLAUDE.md "External clients"). Port growth falls under the L23 guardrail: `tests/test_architecture.py` has a `SOURCE_CONTROL_METHODS` list (04-03-PLAN also extends it) and `tests/test_ports_contract.py`, `tests/fakes.py::FakeSourceControl`, `tests/test_git_client.py` (real repos via `tests/gitrepos.py`) need the new method in the same change.

---

### `src/code_factory/scoring.py` and `src/code_factory/stats.py` (utility, pure transform)

**Analog:** `watchdog_checks.py` [main] 1-110: pure functions over a frozen snapshot dataclass, closed `StrEnum` of names, frozen `Finding` dataclass, no I/O.

```python
class CheckName(StrEnum):
    TICK_SILENT = "tick_silent"
    ...


@dataclass(frozen=True)
class Finding:
    check: CheckName
    task_id: str | None
    observed: str
    threshold: str
    source: str
    key: str


@dataclass(frozen=True)
class WatchdogSnapshot:
    now: datetime
    config: FactoryConfig
    tasks: Sequence[Task] = ()
    pipelines: Mapping[str, Pipeline] = field(default_factory=dict)
    entered: Mapping[str, datetime | None] = field(default_factory=dict)


def run_stalled(snapshot: WatchdogSnapshot) -> list[Finding]:
    findings: list[Finding] = []
    for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id):
        ...
```

Shape to follow: `TaskHistory(task: Task, journal: Sequence[JournalEntry], prompt_hashes: Mapping[str,str], pipeline_hash: str)` frozen input; `task_outcome(history) -> TaskOutcome`, `run_scores(history) -> list[RunScore]`, `stats_report(histories, flag_after) -> StatsReport`, `recurring_failures(...)` returning sorted (stage, FailureKind, distinct task count) with `>= flag_after` (tasks not runs). Hashes are computed on read in `task_store` (hashlib is used in `watchdog_checks.py` line 1: `import hashlib`, so stdlib hashing is acceptable in a pure module, but computing it from file bytes is I/O and belongs in the store).

Reuse lifecycle read predicates rather than re-deriving: `is_finished`, `has_run_in_flight` are imported by `watchdog_checks` from `code_factory.lifecycle` [main] lines 18-26, and `FINISHED_STATUSES` is in `code_factory.status` (models.py line 9). `models.py` [main] line 9 shows `from code_factory.status import FINISHED_STATUSES, PARKED_STATUSES, Status`. Note the status-literal AST guard: modules outside `status.py`/`lifecycle.py` cannot name `"done"`, `"failed"`, `"cancelled"` or `Status.DONE` (tests/test_architecture.py `status_findings`). So final-status classification (D-07: done/failed/cancelled) has to come from `status.FINISHED_STATUSES` or a lifecycle predicate, and the text output must use `.value`.

pyproject contracts: copy the "watchdog checks are pure" and "ARCH-02/ARCH-03 core lists" [main] pyproject lines 234-247, 106-132, 154-172: add `code_factory.scoring` and `code_factory.stats` to the no-subprocess list and to "core modules import neither clients nor process", and a new forbidden contract with source `scoring`/`stats` and forbidden `task_store`, `clients`, `process`, `tick`, `stages`, `operations`, `cli`, plus (CONTEXT) no `lifecycle` writers. Also add module-name checks in `tests/test_architecture.py` if you want an AST allowlist like `HEALTH_IMPORT_ALLOWLIST` [WT] lines 12-26.

---

### `tests/test_scoring.py`, `tests/test_stats.py` (test, transform; named table tests)

**Analog:** `tests/test_watchdog_checks.py` [main] 1-70: module-level constants, a builder helper (`journal_entry(stage, status, minutes)`, `snapshot_for(...)`), `FIXED_NOW` and `make_task` from `tests/factories.py`, small named tests per case.

```python
def journal_entry(stage: str, status: Status, minutes: int) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW + timedelta(minutes=minutes),
        from_stage=None,
        from_status=None,
        to_stage=stage,
        to_status=status,
        reason="test",
    )
```

Use `pytest.mark.parametrize` with explicit ids for threshold edges (flag_after 2/3/4 tasks, same task twice counts once, empty journal, only-failed tasks). `tests/factories.py` [WT] has `make_task`, `make_config`, `make_pipeline`, `init_store`, `seed_task`, `snapshot_store`, `run_cli`.

---

### `src/code_factory/operations.py`, `task_store.py` (service/store, batch read)

**Analog:** `Operations.show` / `Operations.status` [WT] 342-362, and `TaskStore.read_artifacts` / `read_journal` / `load_tasks` [WT] 453-499.

```python
def show(self, task_id: str) -> TaskDetails:
    self.store.load_config()
    return TaskDetails(
        task=self.store.load_task(task_id),
        artifacts=self.store.read_artifacts(task_id),
        journal=self.store.read_journal(task_id),
    )


def status(self, task_id: str | None = None) -> StatusReport:
    self.store.load_config()
    loaded = self.store.load_tasks()
    ...
```

Read-only commands call `self.store.load_config()` first (fails on missing config with `StoreError`), then read. `stats()` returns a frozen dataclass result (like `StatusReport`, `TaskDetails`: `@dataclass(frozen=True)`), built as `scoring` over `store.load_tasks()` + `store.read_journal(id)` per task. Unreadable tasks are collected as `TaskLoadError` and reported, not fatal (`load_tasks` 485-499). No tick lock needed for read-only (status does not take it; `plan_tick` does, line 424).

Store additions (put the hash computing and the fixture write here):

```python
def write_text_atomic(target: Path, text: str) -> None: ...   # task_store.py [WT] 139
def read_optional_text(path: Path) -> str | None: ...         # 234
def parse_journal(path: Path, text: str) -> list[JournalEntry]  # 238-245, raises TaskUnreadableError
```

`export` writes `<tasks_dir>/fixtures/<task-id>/` with `write_text_atomic`; `load_tasks` and `_task_dir` iterate `tasks_dir` and filter by `TASK_DIR_PATTERN = ^(T-(\d+))-`, so a `fixtures/` directory is ignored by task scans (verify with a test, it also sits next to `templates/`, `runs`, `STOP`). Make it idempotent (replay-safe): rewrite files atomically, never append. Task files that already exist for export: `BRIEF_FILE`, `SPEC_FILE`, `artifacts/` (read via `read_artifact`), `read_latest_verdict`, `Task.base_sha`.

Error types: raise `StoreError` subclasses (`TaskNotFoundError` for unknown id) so `cli.main` prints `code-factory: ...` and exits 1.

---

### `src/code_factory/cli.py` (controller, request-response)

**Analog:** `status` command [main] parser 155-157, `status_as_json` 239-269, `status_as_text` 272-282, `handle_status` 285-288, `HANDLERS` dict 445-460, `main` 505-560.

```python
    status = commands.add_parser("status", help="list tasks")
    status.add_argument("--json", action="store_true", dest="as_json")
    status.add_argument("task_id", nargs="?", help="show only this task")
...
def handle_status(operations: Operations, args: argparse.Namespace) -> int:
    report = operations.status(args.task_id)
    print(status_as_json(report) if args.as_json else status_as_text(report))
    return EXIT_OK
...
HANDLERS: dict[str, Callable[[Operations, argparse.Namespace], int]] = {
    "init": handle_init, "add": handle_add, "status": handle_status, ...
}
```

Add `stats` (`--json`), `export` (`task_id`), handlers named `handle_stats`/`handle_export`, entries in `HANDLERS`, and pure formatters `stats_as_text` / `stats_as_json` (`json.dumps(payload, indent=2)`, enum `.value`, `isoformat()` for datetimes, as in `status_as_json`). Errors: add nothing; `StoreError` and `InvalidInputError` are already caught in `main` (lines ~548-560) and printed as `code-factory: {error}` with exit 1. `lifecycle dump` special-case at the top of `main` (line 514) shows how a command can skip the store; `stats` must not (needs `--tasks-dir`).

Test: `tests/test_lifecycle_command.py` [WT] pattern with `init_store(tmp_path)` and `run_cli(capsys, "--tasks-dir", str(root), "stats")` returning `(code, out, err)`. Seed journals with `seed_task` (`tests/factories.py` 102).

---

### `pyproject.toml` (config)

Add contracts as in "scoring/stats" above. Run `uv run lint-imports` (part of `make verify`).

---

### `tests/test_architecture.py` and renamed-stage test fixes (test)

**Analog:** itself [WT] 188-196:

```python
def test_forbidden_names_cover_every_status_and_default_stage() -> None:
    assert len(status_names()) == 8
    assert {"queued", "cancelled"} <= status_names()
    assert len(default_stage_ids()) == 7
    assert {"discuss", "review"} <= default_stage_ids()
```

Becomes 8 ids and `{"discuss", "human_review"}`. The scan test at lines 160-170 uses the literal `"review"` inside a test source string and expects `'review'` hit; keep it passing with `"human_review"` or leave the synthetic source (it tests the scanner against `default_stage_ids()`, so `"review"` stops being a stage id and its expected finding list changes: update the source string).

Rename fan-out (grep-verified, [WT]): `tests/test_pipeline.py` 29-30, 43, 58, 568-630; `tests/test_lifecycle_command.py` 11, 46, 78; `tests/test_dispatch.py` 49, 92, 102, 149; `tests/test_operator_commands.py` 61-496; `tests/test_tick_reconcile.py` 56-453; `tests/test_tick_crash.py` 265-277; `tests/test_smoke_tick.py` 46-47. Keep `pipeline.prompts["review"]` keys in sync with the new stage name `human_review` (prompts dict is keyed by stage name, `models.Pipeline.prompts`). Docs naming the old ids: `docs/architecture/{overview,workflow,decision_log,ideal_decisions}.md`, `docs/design/v0.md`, `docs/ideas/2026-11-09-red-base-check.md`, and four `docs/tech_debt/active/*` items. Per D-11, rewrite live docs only; leave `.planning/` history and old decision-log entries.

---

### `tests/test_tech_debt_labels.py` (test, file-I/O) for D-04

**Analog:** `scan_package` in `tests/test_architecture.py` [WT] lines ~137-146 (walks a directory with `rglob`, collects findings as strings, test asserts `== []`):

```python
def scan_package(exempt_files: set[str], findings_of: Callable[[str], list[str]]) -> list[str]:
    report: list[str] = []
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        relative = path.relative_to(PACKAGE_DIR)
        ...
        report.extend(f"{relative} {finding}" for finding in findings_of(path.read_text()))
    return report
```

Shape: `label_findings(text) -> list[str]` as a pure function plus named unit cases (valid, missing Severity, bad Effort value, `Effort: low | high` template placeholder), then one test running it over `Path(__file__).parents[1] / "docs/tech_debt/active"` with `rglob("*.md")` (skip `INDEX.md`/`TEMPLATE.md` if located there; they are one level up). Valid values: `Severity: blocker|must|nice`, `Effort: low|high`; match at line start, case-insensitive, same as the lenient feeder rule [04-03-PLAN] (the feeder parser stays lenient, this is the strict gate). Locate the repo root the way `PACKAGE_DIR = Path(lifecycle.__file__).parent` does, or via `__file__`.

Current label line in the template [WT] `docs/tech_debt/TEMPLATE.md`:

```
Severity: <blocker | must | nice>
Status: active
```

04-03-PLAN adds `Effort: <low | high>` right after `Severity:` on main; check for overlap and only add the one-line rubric for `low | high` (D-04). Existing items look like `docs/tech_debt/active/2026-11-10-gsd-quick-needs-target-roadmap.md` (`Severity: must` on line 3). Main has about 62 matching files under tech_debt/tests; the 51 active items are on main, this worktree has only one item, so run the backfill on the rebased tree.

---

### `infra/factory/Dockerfile`, `Makefile`, `compose.yaml` (infra, D-01/D-02)

**Analog:** version pins and `factory.build` target [WT].

```dockerfile
ARG T3_VERSION=0.1.7
ARG CLAUDE_CODE_VERSION=2.1.318
...
RUN curl -fsSL ... https://astral.sh/uv/${UV_VERSION}/install.sh | sh \
 && uv python install --default ${PYTHON_VERSION}
...
COPY --chown=factory:factory infra/factory/entrypoint.sh /usr/local/bin/factory-entrypoint
```

```make
factory.build:
	$(FACTORY_COMPOSE) build
```

Build context is `../..` (repo root) in `compose.yaml` [WT], so `COPY` sees the working tree. D-01 requires `git archive <ref>` input instead. Pattern to compose: `make factory.build REF=<sha>` runs `git archive --format=tar <REF> | ...` into a build input (for example a temp dir or a tar the Dockerfile `ADD`s) after checking `REF` and the sha exists, passes `CODE_FACTORY_REF` as a compose build arg (`build.args:`), and the Dockerfile does `uv tool install` from the archive (the install the SC7 smoke does is `uv build --wheel` + `uv tool install --force <wheel>`, see 04-05-PLAN task 1 text and `tests/test_smoke_tick.py install_build`). Guard patterns for required variables in the Makefile [WT]:

```make
worktree.new:
	@test -n "$(SLUG)" || { echo "SLUG= required"; exit 1; }
```

Copy that `@test -n "$(REF)" || { echo "REF= required"; exit 1; }` style. `.PHONY` line at the top lists every target; add any new one. Do not add a guarded `factory.update` target (D-02). Plan 04-04 touches the same four infra files (daemon, `factory.up`, entrypoint) **[04-04-PLAN]**: sequence the plans, and the entrypoint `factory-daemon &` line works once code-factory is on PATH.

Operator guide: `docs/guides/factory-container.md` sections are `Secrets (once)`, `Run`, `Watch container threads`, `Link into the host T3 desktop`, `Codex (deferred)`. Add a "Update the pinned runner" section with the D-02 sequence and the rollback sentence in the same imperative style.

---

### `docs/architecture/decision_log.md` (docs)

**Analog:** the L26 entry shape described in `04-05-PLAN.md` Task 2 (groups, then `Reason:` and `Operator decisions (...)`) **[04-05-PLAN]**; read existing L24/L25 in the file for the actual style. One entry, `L27` if Phase 4 takes `L26` (ASSUMPTION in CONTEXT D-19; verify on rebased main). It must log D-11..D-17 with options, and amend L18 (default pipeline) and L20 (MVP-done wording per D-08).

---

## Shared Patterns

### Single writer of state (L03)
**Source:** `Tick._commit` [main] 853-884. All new journal facts are produced through it. `stats`/`export` call only read methods of `TaskStore`; never `save_task`/`save_transition`. Agents write only artifacts via `code-factory report` (`Operations.report`).

### Typed errors surfaced by CLI
**Source:** `cli.main` [main] ~548-560: `StoreError`, `InvalidInputError`, `IllegalTransitionError`, `AgentIDEError`, `CodeHostError`, `SourceControlError`, `UsageFormatError`, `TickRefusedError` are printed as `code-factory: {error}` and return `EXIT_OPERATION_ERROR` (1). New operation errors subclass `StoreError` or `InvalidInputError` (`operations.py` [WT] 37-60 show the style: `super().__init__(f"...")` plus attributes).

### Pure core import discipline
**Source:** pyproject contracts [main] and `tests/test_architecture.py` allowlists. New pure modules join the ARCH-02 no-subprocess list and the "core modules import neither clients nor process" list; AST allowlist test pattern is `imported_modules(Path(module.__file__).read_text()) <= ALLOWLIST` [WT] lines 29-75.

### Stage-id and status-literal guards
**Source:** `tests/test_architecture.py` `stage_id_findings` / `status_findings`. No new `src` module may contain a string equal to a default stage id or a status value (except `status.py`, `lifecycle.py`, `clients/`). New prompt/yaml strings are fine (not `.py`). Stats text must print values obtained at runtime.

### Logging
**Source:** `Tick._commit` `logger.info("task transition", extra={...})`; `cli.LOG_FIELDS` whitelist [main] lines 49-70+. Add any new structured field name to `LOG_FIELDS` or it is dropped from output. Plain ids, status, attempt count, no raw payloads.

### Test helpers
**Source:** `tests/factories.py` (`make_task`, `make_config`, `make_pipeline`, `init_store`, `seed_task`, `set_config_block`, `run_cli`, `FIXED_NOW`), `tests/fakes.py` (`FakeAgentIDE`, `FakeCodeHost`, `FakeSourceControl`). `set_config_block(store, **blocks)` writes a `stats:` or `lifecycle:` override into `factory.yaml` for CLI tests (D-08 override test: `tests/test_lifecycle_command.py` `write_override` + `check`).

### Criterion 4 override test (D-08)
**Source:** `tests/test_lifecycle_command.py` [WT] 14-30 and 55+: `write_override(store, lifecycle)`, `write_pr_body(store)`, `check(capsys, root)`. Override replaces the whole list (nothing is merged), so the test writes the full 7-stage list minus `acceptance_run` plus a `kind: command` stage with `run:` (for example `uv run lint-imports`); the command stage with no `run` uses the target's `verify_command`. A run-one-task variant follows `tests/test_e2e_pipeline.py` (not read in detail; planner to open it).

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| runner sha embedding (D-03) | config | file-I/O | Nothing records a build identity today. Options for planner: `ARG CODE_FACTORY_REF` into an `ENV` or a file written at build, read once by the runner (a client/boundary module, not pure core) and passed into `Tick` as a constructor value like `now`. |
| `export` fixture directory writer | store | file-I/O | No code writes outside a task dir. Closest is `write_text_atomic` [WT] task_store.py 139; the `fixtures/` dir layout is new. |
| per-case acceptance record (list of objects) | report schema | transform | `FieldType` has no list-of-object; encode as `list[str]` or extend `FieldType` (see `reports.py` `FIELD_ANNOTATIONS`). |
| fresh-session write-access stage (D-10) | executor | event-driven | Verifier path forces a different provider and a read-only side worktree; implementer path reuses one thread. A third mode needs a new `StageSpec` flag and a T3 capability check. |
| feeder, `prefer`, `Effort:`, daemon, `day_spend.json` | various | various | Not in code yet; shapes only in 04-03/04-04/04-05 plans (cited above). |

## Metadata

**Analog search scope:** `src/code_factory/**`, `tests/**`, `infra/factory/**`, `Makefile`, `pyproject.toml`, `docs/tech_debt/**`, `docs/guides/**`, `.planning/phases/04-*/04-0[345]-PLAN.md`.
**Files scanned:** about 35 read or grepped; main-version files via `git show main:` for `models.py`, `tick.py`, `cli.py`, `watchdog_checks.py`, `tests/test_watchdog_checks.py`.
**Pattern extraction date:** 2026-11-10
