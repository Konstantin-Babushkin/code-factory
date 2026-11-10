# Phase 4: Watchdog, Alerts and Debt Feeder - Pattern Map

**Mapped:** 2026-11-10
**Files analyzed:** 19 new/modified
**Analogs found:** 18 / 19

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|---|---|---|---|---|
| `src/code_factory/watchdog.py` | service (pure checks + runbook) | transform / batch | `src/code_factory/health.py` (+ `lifecycle.decide_dispatches`) | role-match |
| `src/code_factory/alerts.py` | service | event-driven, file-I/O (jsonl ledger) | `clients/telegram.py` (port use) + `task_store.append_journal_line` (append) | partial |
| `src/code_factory/debt_feeder.py` | service (pure parse/rank + feed) | transform, CRUD (creates task) | `operations.Operations.add` + `lifecycle.decide_dispatches` sort | role-match |
| `src/code_factory/daemon.py` | service (scheduler) | batch / event-driven | `process.run` (subprocess+timeout); pure part: `health.backoff_end` | partial |
| `models.py`: `WatchdogConfig`, `DebtFeederConfig` fields, `Task.source`, `FactoryConfig.watchdog`, tick interval | model | config | `BackoffConfig`, `BudgetConfig`, `DebtFeederConfig` in `models.py` | exact |
| `ports.py`: `SourceControl.list_files_at_ref` / `read_file_at_ref` | port | request-response | `SourceControl.fetch_base` | exact |
| `ports.py`: `AgentIDE.ping` (optional) | port | request-response | `AgentIDE.show` | role-match |
| `clients/git.py`: list/read at ref | client | request-response | `GitClient.fetch_base` + `_run` | exact |
| `clients/t3.py`: ping | client | request-response | existing `T3Client.show` | exact |
| `tests/fakes.py`: `FakeSourceControl` additions | test fake | recording | `FakeSourceControl` | exact |
| `tests/test_ports_contract.py`: list/read contract | test | contract | `build_source` fixture + source tests | exact |
| `task_store.py`: `write_day_spend` / `read_day_spend` | store | file-I/O | `write_last_tick_at` / `read_last_tick_at` | exact |
| `tick.py`: write `day_spend.json`, call feeder after reconcile | runner | CRUD | `Tick.run`, `_run_locked` | exact |
| `cli.py`: `watchdog`, `daemon` commands | controller | request-response | `handle_tick_run`, `HANDLERS`, `default_collaborators` | exact |
| `tests/test_watchdog.py`, `test_alerts.py`, `test_debt_feeder.py`, `test_daemon.py` | test | table tests | `tests/test_health.py` | role-match |
| `pyproject.toml` import-linter contracts | config | n/a | existing `health imports no rules...` contract | exact |
| `tests/test_architecture.py` allowlists | test | AST guard | `HEALTH_IMPORT_ALLOWLIST` test | exact |
| `infra/factory/{entrypoint.sh,compose.yaml,secrets/}` | config | n/a | `claude_token` / `gh_token` wiring | exact |
| `docs/tech_debt/TEMPLATE.md`, `decision_log.md` L26, `design/v0.md` | docs | n/a | existing entries | exact |

## Pattern Assignments

### `src/code_factory/watchdog.py` (pure checks, transform)

**Analog:** `src/code_factory/health.py` (pure, frozen dataclass verdicts, no I/O). The watchdog reuses `run_health`, `is_over_task_budget`, `is_over_day_budget`, `day_start`; never copy their logic (SC4).

**Imports and verdict shape** (health.py 1-29):
```python
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from code_factory.models import BackoffConfig, FactoryConfig, ...

@dataclass(frozen=True)
class HealthVerdict:
    health: RunHealth
    observed_minutes: int
    threshold_minutes: int | None
```
Model `Finding` the same way: `@dataclass(frozen=True) class Finding: check: CheckName; task_id: str | None; observed: str; threshold: str; source: str` (D-08 `{check, task, observed, threshold, source}`). `CheckName` as a `StrEnum` like `RunHealth`. Minute math: reuse `_whole_minutes` style (`max(0, int(age.total_seconds() // 60))`, health.py 43-44), but that helper is private; make the watchdog's own `_minutes_since` or promote it in a separate task.

**Reuse for `run_stalled`** (health.py 47-58): call `run_health(task.run, task.stage, config, now)` and map `STALLED`/`TIMED_OUT` to a finding; do not re-derive.

**Budget predicates** (health.py 92-97): `is_over_task_budget(task.cost_usd, config)`, `is_over_day_budget(day_usd, config)`. Check debt `2026-11-09-budget-limit-compare-lives-twice.md` first (CONTEXT canonical refs).

**Gate/WIP facts** (lifecycle.py 198, 487-495): `has_run_in_flight`, `waiting_gate_kind(task, pipeline)`, `waiting_at_pr_gate`. WIP count copy from `decide_dispatches` (lifecycle.py 578-582):
```python
review_count = sum(
    1 for t in tasks if waiting_gate_kind(t, pipelines[t.id]) is StageKind.PUBLISH_PR
)
```
Compare to `config.wip_review_cap`. AST guard: no stage id or status literal outside `status.py`/`lifecycle.py`, so use `Status.X` enum members and `StageKind`, never strings.

**Read-only store view:** watchdog takes `store.load_tasks()` (task_store.py 485), `store.read_last_tick_at()` (434-445), `store.read_journal(task_id)` (453), new `read_day_spend()`. Pass these in as values or a small Protocol so `watchdog` never imports `lifecycle` writers (only `lifecycle` read predicates are needed; the context says watchdog -> `health`, `ports`, `models`; if lifecycle predicates are required, either pass computed facts in or loosen the contract explicitly and log it in L26).

**Runbook actions** (D-10/D-11): closed `StrEnum` `Action {ALERT, RUN_TICK}`; `run_tick` invokes a callable injected from `cli.py` (subprocess via `process.run`), `alert` calls `alerts.deliver`. Decide/do split: `plan_actions(findings, config) -> list[Action]` pure, then executor.

**Tick-silence precedent for "no file yet":** `read_last_tick_at` returns `None` when absent; define `tick_silent` behavior for `None` explicitly (discretion).

**Test analog:** `tests/test_health.py` 1-50: `config_with(**changes)` builds `FactoryConfig.model_validate({"target": {"repo_url": ...}, **changes})`, `FIXED_NOW` from `tests/factories.py`, `make_task(...)`. "Store unchanged" test: snapshot the tasks dir tree bytes before/after with a fake tick runner.

---

### `src/code_factory/alerts.py` (service, event-driven + append-only ledger)

**Analogs:** `ports.Notifier` / `NotifierError` (ports.py 75-79, 133-134) for delivery; `task_store.append_journal_line` (task_store.py 159) and `write_text_atomic`/`fsync_directory` (116-143) for the durable append; `FakeNotifier` (fakes.py 257-265) for tests.

**Imports (ports only, per D-02 / contract):**
```python
from code_factory.models import ...
from code_factory.ports import Notifier, NotifierError
```
Ledger file I/O: `alerts.py` is not in the "pure core" no-subprocess list, but it must not import `clients` or `task_store` (contract: `alerts` -> `ports`, `models`). Do plain `pathlib` append in `alerts.py` itself (it owns `alerts.jsonl`), mirroring `append_journal_line` fsync discipline; do not import `task_store` helpers.

**Error shape** (ports.py 75-79):
```python
class NotifierError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(f"notification failed: {detail}")
        self.detail = detail
```
`deliver()` catches `NotifierError` only, records `attempts` + `last_error` in the ledger, stops after N=5 (D-04), logs with `extra={"alert_key":..., "attempt":...}`. Never log the message body raw if it holds PR text? (message is operator-facing; log the key, not the text.)

**Truncation:** constant `MAX_DETAIL_CHARS` style like `process.py` line 12 (`MAX_DETAIL_CHARS = 500`); use ~1000 with an ellipsis. Closes debt `2026-11-09-telegram-no-length-cap` (move that file to `resolved/` in the same commit per AGENTS.md).

**Fake/test:** `FakeNotifier(error=NotifierError(...))` raises once then succeeds (fakes.py 261-265): use it to test send-fail-then-retry and bounded give-up.

---

### `src/code_factory/debt_feeder.py` (pure parse/rank + feed)

**Analog 1 (task creation):** `Operations.add` (operations.py 190-240): resolve pipeline, `lifecycle.initial_position`, `JournalEntry(... reason="created")`, `with self.store.tick_lock()`, `self.store.next_task_id()`, `self.store.create_task(task, brief_text, entry, pipeline)`, then a structured `logger.info("task created", extra={...})`. The feeder lives in `tick` which already holds the lock (`Tick.run`, tick.py 257), so it must NOT re-enter `tick_lock` (flock): factor the lock-free body out of `add` or build the task in the feeder with `kind=TaskKind.DEBT`, `source=<path>`.
```python
task = Task(
    id=self.store.next_task_id(),
    slug=slug,
    title=title,
    kind=TaskKind.FEATURE,  # DEBT for feeder
    priority=priority,
    stage=position.stage,
    status=position.status,
    created_at=created_at,
    base_ref=config.target.base_ref,
)
```
Reuse `slug_from_title` (operations.py 105) -- note `operations` must not be imported by `tick` (import-linter contract "tick composes nothing"); keep the feeder's task-building in `debt_feeder.py` or take a `create` callable.

**Analog 2 (ordering):** `decide_dispatches` sort key (lifecycle.py ~585):
```python
key = lambda t: (t.kind is not TaskKind.FEATURE, t.priority, t.created_at, t.id)
```
Use the same tuple-key style for debt items: `(primary_rank, secondary_rank, date)`; rank missing field as last (D-20), severity blocker > must > nice, effort low < high.

**Idle test (D-16):** "no task with `Status.QUEUED` or `Status.RUNNING`" over `loaded.tasks`; waiting/review do not block.

**Idempotency (D-17):** set of `task.source` over all tasks (including finished) from `store.load_tasks()`; skip paths already present.

**Reading backlog (D-19):** via new `SourceControl.list_files_at_ref` / `read_file_at_ref` after `fetch_base` (tick already has `self.source_control`, tick.py 244). Treat `SourceControlError` per file as skip+log (D-20); `fetch_base` raising: log + skip feeding, never fail the tick.

**Parsing:** lenient `Label: value` line match, labels from `DebtFeederConfig`. Pure function `parse_item(path, text, labels) -> DebtItem` (frozen dataclass), table tests.

**Hook point** (tick.py 294-305): after reconcile and publish gates, before `decide_dispatches`:
```python
loaded = self.store.load_tasks()
gated = self._check_publish_gates(loaded, config)
...
if gated:
    loaded = self.store.load_tasks()
if self.store.is_stopped():
    ...
# feeder goes here; reload tasks if it created one
```
Wrap in `self._isolated`-style try/except so feeder failure never blocks dispatch.

---

### `src/code_factory/daemon.py` (scheduler)

**Analog:** `process.run` (process.py 40-): `run(argv, *, cwd, env, timeout, stdin_text=None) -> ProcessResult`, raises `ProcessTimeoutError` / `ProcessStartError`; kills hung child (uses `signal`, `time.monotonic`). Daemon runs `code-factory tick` and `code-factory watchdog` via it with a timeout; imports `process` only (D-13 contract).

**Pure decision:** model on `health.backoff_end(backoff, failures, now) -> datetime` (health.py 67-68) and `run_health`: `next_due(last_run: datetime | None, interval: timedelta, now: datetime) -> bool`; fake-clock table tests (see `test_health.py` pattern, `FIXED_NOW`). Loop shell takes injected `now` and `sleep` callables (same `now: Callable[[], datetime]` injection as `Tick.__init__`, tick.py 235-236).

**Logging:** `logger = logging.getLogger(__name__)` with `extra={...}` as in tick.py 315-325.

---

### `src/code_factory/models.py` (config models)

**Analog:** `BackoffConfig`/`BudgetConfig`/`DebtFeederConfig`/`AlertsConfig` (models.py 198-229), all `FrozenModel`s with defaults; `FactoryConfig` optional blocks via `X | None = None`, defaulted blocks via `Field(default_factory=...)`.
```python
class BackoffConfig(FrozenModel):
    base_seconds: int = 60
    max_seconds: int = 1800


class DebtFeederConfig(FrozenModel):
    enabled: bool
    source_glob: str
```
Add: `WatchdogConfig` (defaults per L19: tick_silent 15, stuck_in_state 240, `check_every_minutes`, per-check `threshold`+`action` with `Action` StrEnum), put into `FactoryConfig` as `watchdog: WatchdogConfig = Field(default_factory=WatchdogConfig)` (D-07 built-in defaults; `alerts` stays `| None`). Extend `DebtFeederConfig` with `source_glob` default `docs/tech_debt/active/**/*.md`, `prefer: Literal["severity","effort"]`/StrEnum default severity, label fields; `gate` already removed (L21). Add `tick` interval key (discretion). `Task.source: str | None = None` beside `pr_url` (models.py 157); frozen + `extra` behavior: check `FrozenModel` (line 11) so old `task.yaml` still loads (new optional field is safe).

Tests: `tests/test_models.py`.

---

### `ports.py` + `clients/git.py` + `tests/fakes.py` + contract tests (SourceControl list/read at ref)

**Port analog** (ports.py 109-111): add beside `fetch_base`:
```python
def list_files_at_ref(self, checkout: Path, ref: str, glob: str) -> list[str]: ...
def read_file_at_ref(self, checkout: Path, ref: str, path: str) -> str: ...
```
(`ports.py` import allowlist is `models, datetime, pathlib, typing`; no new imports allowed.) Errors: raise `SourceControlError(operation, detail)` (ports.py 62-66).

**Client analog** `GitClient.fetch_base` (git.py 95-105) + `_run`/`_failure`/`_ref` (git.py 270-286):
```python
def fetch_base(self, worktree: Path, base_ref: str) -> str:
    self._ref(base_ref, "fetch")
    fetched = self._run("fetch", worktree, ["fetch", REMOTE, base_ref])
    if fetched.returncode != 0:
        raise self._failure("fetch", fetched)
    ...
    logger.info("base fetched", extra={"base_ref": base_ref, "base_sha": sha})
```
Implement with `git ls-tree -r --name-only <ref>` (filter glob in Python via `fnmatch`/`PurePath.full_match`, since `**` semantics are not git's) and `git show <ref>:<path>`; validate `ref` and `path` with `_ref` (reject leading `-`); use `-z` for names like `_parse_worktrees` (git.py 48) does. ASSUMPTION: ref form `origin/<base_ref>` after `fetch_base` updates it; `fetch_base` fetches into `FETCH_HEAD` only (git.py 97), so the ref `origin/main` may be stale; planner should either pass the returned sha from `fetch_base` (as `rebase` does with `base_sha`) or verify. Prefer the sha.

**Fake analog** (fakes.py 268-333): recording dataclass with `error: SourceControlError | None`, `_raise_scripted_error()` first line of each method, fields for scripted data (`files_at_ref: dict[str, str]`) and recorded calls lists.

**Contract analog** (test_ports_contract.py 429-471): extend `SourceWorld` StrEnum, `fake_source` match, and `build_source` real branch using `commit_file`/`publish_base` from `tests/gitrepos.py`; add tests in style of `test_source_control_fetches_a_base_and_rebases_cleanly` (484-492). Add a test of `FakeSourceControl` as in 526-536.

---

### `AgentIDE.ping` (optional) and `clients/t3.py`

**Analog:** `AgentIDE.show` / `T3Client.show`; error taxonomy `AgentIDEUnavailable` (ports.py 25) is exactly the `t3_unreachable` signal, with fixture `tests/fixtures/t3/err_server_down.txt`. The exact t3 call is unverified (CONTEXT): stop-and-ask / verify with a real `t3` call before choosing; add a fixture + `FakeAgentIDE` method + contract test (`tests/test_ports_contract.py`, `tests/test_smoke_t3.py`). Alternative with no new port method: catch `AgentIDEUnavailable` from `find_thread`/`show` of an existing thread.

---

### `task_store.py`: `day_spend.json` and `tick.py` writer

**Analog** (task_store.py 434-445, constants line 35 `LAST_TICK_FILE = "last_tick_at"`):
```python
def write_last_tick_at(self, at: datetime) -> None:
    write_text_atomic(self.tasks_dir / LAST_TICK_FILE, at.astimezone(UTC).isoformat())


def read_last_tick_at(self) -> datetime | None:
    text = read_optional_text(path)
    if text is None:
        return None
    try:
        return datetime.fromisoformat(text.strip())
    except ValueError as error:
        raise TaskUnreadableError(path, "not an ISO 8601 timestamp") from error
```
Add `DAY_SPEND_FILE = "day_spend.json"`, a frozen `DaySpend(day: date, usd: float)` pydantic model (parse with `model_validate_json`, convert `ValidationError` to `TaskUnreadableError`, like `read_task` / `parse_journal` at task_store.py 166, 238). Writer in `Tick.run` next to `write_last_tick_at` (tick.py 259) using `spend.day_usd` from `_spend_snapshot`; note `_run_locked` returns only `TickReport`, so either put `day_usd` on `TickReport` or write inside `_run_locked`. Also write on the `_stopped` path? Decide: stopped tick spends nothing; keep last value but the `day` key makes stale data detectable (watchdog must ignore a `day` != today).

---

### `cli.py`: `watchdog`, `daemon` commands

**Analogs:** `build_parser` (cli.py 113), `HANDLERS` dict (406-423), `handle_tick_run` (325-337) for output + `LockHeldError`, `default_collaborators` (426-437) as the composition root, `main` (440-483) for error mapping to `EXIT_OPERATION_ERROR`.
```python
if args.command == "tick" and not args.dry_run:
    collaborators = collaborators or default_collaborators(os.environ)
    return handle_tick_run(Tick(operations.store, collaborators, operations.now))
return HANDLERS[args.command](operations, args)
```
Watchdog: build `Notifier` here: `TelegramClient.from_environ(os.environ, destination=config.alerts.destination)` only when `config.alerts` is set (D-07: otherwise log error "alerts not configured", exit 0); catch `NotifierError` from missing token at construction (telegram.py 54-56) and treat as delivery failure, not crash. Add to the `except (...)` tuple in `main` anything new. `Collaborators` (tick.py 103-110) is a frozen dataclass: add a notifier to a separate watchdog collaborators dataclass, not to tick's (D-01: tick never touches `Notifier`). `run_tick` action must run `code-factory tick` as a subprocess via `process.run` (D-11), cli injects it. `cli` is the only module allowed to import clients (contract "tick composes nothing", pyproject 196-204).

Tests: `tests/test_cli.py`, `tests/test_show_and_tick.py` patterns (inject `collaborators=`).

---

### `pyproject.toml` import-linter and `tests/test_architecture.py`

**Analog contract** (pyproject 168-179):
```toml
[[tool.importlinter.contracts]]
name = "health imports no rules, store or client (L18, ROADMAP SC6)"
type = "forbidden"
source_modules = ["code_factory.health"]
forbidden_modules = ["code_factory.lifecycle", "code_factory.task_store", "code_factory.clients", "code_factory.process", "code_factory.tick", "code_factory.stages"]
```
Add: watchdog contract (forbid `clients`, `tick`, `operations`, `cli`, `stages`; decide on `lifecycle`/`task_store` per the D-section note), `alerts` (forbid everything but `models`, `ports`), `daemon` (forbid all but `process`). Also add `watchdog`, `alerts`, `debt_feeder` as appropriate to the "no subprocess or network" list (pyproject 105-129; NOT `daemon`/`watchdog` if the runbook spawns subprocess via `process`) and "core modules import neither clients nor process" (151-166). `tick` must be allowed to import `debt_feeder`. Independence among `clients.*` already covers any new client.

**Architecture test analog** (test_architecture.py 8-40, 62-70): `imported_modules(source)` AST helper and `*_IMPORT_ALLOWLIST` sets; add `ALERTS_IMPORT_ALLOWLIST` etc. Respect the AST guard on stage/status literals (`STATUS_EXEMPT_FILES = {"status.py","lifecycle.py"}`, line 33) -- new modules must use enums, not strings.

---

### `infra/factory/*` (secret, entrypoint, compose)

**Analog secret wiring:** compose.yaml 16-18 and 28-32 (`claude_token`), entrypoint.sh 10-14:
```sh
if [ -r /run/secrets/claude_token ]; then
  CLAUDE_CODE_OAUTH_TOKEN="$(cat /run/secrets/claude_token)"
  export CLAUDE_CODE_OAUTH_TOKEN
fi
```
Add `telegram_token` secret (compose `secrets:` list + top-level `file: ./secrets/telegram_token`; `secrets/.gitignore` already ignores everything but itself). Key constraint (D-14): token must reach the watchdog only, not agents; `claude_token` is exported in the shell that `exec "$@"` t3 server, so a plain `export TELEGRAM_BOT_TOKEN` would leak into the agents' env. Instead read the secret file for the daemon only, e.g. start the daemon on its own line with the variable scoped: `TELEGRAM_BOT_TOKEN="$(cat /run/secrets/telegram_token)" code-factory daemon &` before `exec "$@"` (subprocess env of the daemon is inherited by tick too; either scope it to the watchdog subprocess by having `daemon` read the file, or accept tick inheriting and ensure `process.secret_values`/`SECRET_NAME_SUFFIXES` (`_TOKEN`) redaction covers it, process.py 15). Raise this with the planner as an explicit decision. Note `process.run` is passed an explicit `env` mapping; agents spawned via t3 get t3's env, not tick's, so scoping to the daemon is sufficient.

Background line goes before `exec "$@"` (entrypoint.sh 33). `restart: unless-stopped` already restarts the container if t3 dies; a dead background daemon is not restarted (surface; watchdog cannot see daemon death -> HB-01 deferred).

---

### Docs

- `docs/tech_debt/TEMPLATE.md`: add `Effort: <low | high>` line after `Severity:` (template content seen: lines `Severity:`, `Status:`, `Date:`, `Source:`).
- `docs/architecture/decision_log.md`: new `L26` entry in the format of existing L19-L25 (read the file before writing; not read here).
- `docs/design/v0.md` sections 7, 9, 10, 11, 13 per CONTEXT.
- Debt files: move `2026-11-09-telegram-no-length-cap.md` to `resolved/` with commit sha + INDEX row move in the same commit.

## Shared Patterns

### Logging on decision branches
**Source:** `tick.py` 315-325, `git.py` 104
```python
logger.info(
    "dispatch decision",
    extra={
        "task_id": task.id,
        "decision": ...,
        "reason": ...,
        "attempt": task.attempt,
        "run_id": ...,
    },
)
```
Apply to watchdog findings, alert sends/skips/give-ups, feeder pick/skip, daemon launches/timeouts. Never log tokens; Telegram client redacts via `process.redact` (telegram.py 120).

### Frozen typed models, typed results over exceptions
**Source:** `models.FrozenModel`, `health.HealthVerdict`, `lifecycle.DispatchDecision`. Apply to `Finding`, `Alert`, `DebtItem`, ledger records (pydantic for jsonl records, per AGENTS.md "Pydantic or dataclasses").

### Atomic, single-writer file writes
**Source:** `task_store.write_text_atomic` / `append_journal_line` / `fsync_directory` (task_store.py 116-165). Apply to `day_spend.json` (runner-owned) and `alerts.jsonl` (alerts-owned, outside task dirs, L03).

### Injected clock
**Source:** `Tick.__init__(store, collaborators, now: Callable[[], datetime])`; tests use `FIXED_NOW` (`tests/factories.py`). Apply to watchdog, alerts (timestamps), daemon.

### Composition root
**Source:** `cli.default_collaborators` (cli.py 426-437). Clients are built only in `cli.py`; domain modules receive ports.

### Table tests + fakes
**Source:** `tests/test_health.py` (`config_with`, parametrized cases), `tests/fakes.py` recording dataclasses with one-shot scripted `error`. Test factories: `tests/factories.py` `make_task(...)` (add `source=` param).

### Error handling at CLI edge
**Source:** `cli.main` except tuple -> `print(f"code-factory: {error}", file=sys.stderr)`; `return EXIT_OPERATION_ERROR`.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `daemon.py` long-running loop | scheduler | event-driven | No loop or long-lived process exists in the codebase; only pure-decision (`health`) and one-shot subprocess (`process.run`) analogs. Planner uses D-13 as spec. |
| `alerts.jsonl` ledger reader/appender | store | append-only JSONL | Closest is the journal (`task_store.append_journal_line`, `parse_journal`), but it is per-task and imported from `task_store`, which `alerts` may not import. |
| t3 ping | client | request-response | Exact t3 CLI call unverified (CONTEXT); needs a real check before planning. |

## Metadata

**Analog search scope:** `src/code_factory/` (all top-level modules, `clients/`), `tests/` (fakes, factories, ports contract, architecture, health), `pyproject.toml`, `infra/factory/`, `Makefile`, `docs/tech_debt/TEMPLATE.md`
**Files scanned:** about 25 read in whole or in part
**Not read (planner must read before editing):** `docs/architecture/decision_log.md`, `docs/design/v0.md`, `clients/t3.py`, `tests/gitrepos.py`, `models.py` lines 1-135, `tick.py` `_spend_snapshot`
**Pattern extraction date:** 2026-11-10
