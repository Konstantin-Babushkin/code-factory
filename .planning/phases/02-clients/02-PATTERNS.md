# Phase 2: Clients - Pattern Map

**Mapped:** 2026-11-09
**Files analyzed:** 20
**Analogs found:** 18 / 20

Already landed (02-01), do not redo: `src/code_factory/process.py` (run, redact, failure_detail), `tests/stubs.py`, `smoke` marker (pyproject.toml:73-74), `make smoke` (Makefile:31-32), six import-linter contracts (pyproject.toml:86-151), empty `src/code_factory/clients/__init__.py`.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/code_factory/ports.py` | port (Protocol) + errors | request-response | `process.py` error classes (23-38); `models.py` FrozenModel | role-partial |
| `src/code_factory/models.py` (add ThreadState, ThreadStatus, ThreadSpec, AgentChoice, SendReceipt, PrRef, PrState, Clean/Conflict; edit T3Config, AlertsConfig) | model | transform | `models.py` itself (FrozenModel, StrEnum, AwareDatetime) | exact |
| `src/code_factory/clients/git.py` | client | file-I/O + request-response | `process.py` run/failure_detail | role-match |
| `src/code_factory/clients/t3.py` | client | request-response (JSON parse) | `process.py` + `models.py` pydantic parse | role-match |
| `src/code_factory/clients/github.py` | client | request-response | same as t3 | role-match |
| `src/code_factory/clients/telegram.py` | client | request-response (HTTP) | `process.py` (logging, redact, typed errors) | partial |
| `src/code_factory/operations.py` (init gains checkout + AgentIDE) | service | request-response | `Operations.init` (operations.py:96-98) | exact |
| `src/code_factory/cli.py` (init --checkout, composition seam, error mapping) | controller | request-response | `handle_init` (127-130), `main` (305-327) | exact |
| `tests/fakes.py` | test double | in-memory, recorded calls | `tests/stubs.py` (Stub records) | role-match |
| `tests/fixtures/{t3,gh}/*.json` | fixture | n/a | none (CONTEXT Evidence has recorded shapes) | none |
| `tests/test_client_git.py` | test | real tmp repos | `tests/test_process.py` | role-match |
| `tests/test_client_{t3,github}.py` | test | stub executable | `tests/test_process.py` + `stubs.make_stub` | exact |
| `tests/test_client_telegram.py` | test | local http.server | none for server; logging asserts from `test_process.py` | partial |
| `tests/test_fakes_contract.py` (shared contract) | test | n/a | none | none |
| `tests/test_cli.py` / `test_operator_commands.py` additions (init) | test | request-response | `tests/factories.py` `run_cli`, `init_store` | exact |
| `tests/test_architecture.py` (ports allowlist, clients exempt) | test | AST scan | itself (`imported_modules`, NAME_EXEMPT_DIRS) | exact |
| `pyproject.toml` contracts (ARCH-02 add `ports`; ports allows only models/status) | config | n/a | existing contracts 104-151 | exact |
| `tests/test_smoke_t3.py` | test (smoke) | docker exec | marker + `make smoke` only | partial |
| `Makefile` smoke | config | n/a | Makefile:31-32 already done; verify only | exact |
| `docs/architecture/decision_log.md` L23, design v0 §9/§10, `.planning/intel/constraints.md` | docs | n/a | existing Lxx entries | exact |

## Pattern Assignments

### Every client (`clients/git.py`, `t3.py`, `github.py`)

**Analog:** `src/code_factory/process.py`

Constructor takes argv prefix, timeout, env, cwd (P2-D02). Calls go through `run`; non-zero exit -> typed error with `failure_detail(result, secrets)`.

Imports to use:
```python
from code_factory.process import ProcessResult, failure_detail, redact, run
```
Core API to call (process.py:41-48, 100-102):
```python
def run(argv: Sequence[str], *, cwd: Path | None, env: Mapping[str, str], timeout: float, stdin_text: str | None = None) -> ProcessResult
def failure_detail(result: ProcessResult, secrets: Iterable[str]) -> str   # stderr or stdout, redacted, 500 chars
```
Errors: `ProcessTimeoutError`/`ProcessStartError` (process.py:27-38) subclass `ProcessError`. Client should catch `ProcessError` and re-raise as its port error (`raise ... from None` as process.py does, to avoid leaking argv). Never include argv in messages.

Logging convention (process.py:66-69, 78-85): module `logger = logging.getLogger(__name__)`, constant message, data in `extra={"command":..., "exit_code":..., "duration_ms":...}`. Never message text / bodies / tokens (test asserts `"SECRET" not in str(vars(record))`, test_process.py:129-130). `run` already logs "process finished"; client adds only decision branches (e.g. `delivery`, rebase conflict, "project already exists").

Valued flags as `--flag=value` (CONTEXT P2-D06). Message via stdin `-`.

### `clients/t3.py` (client, request-response; implements AgentIDE)

Analog for parse: pydantic `FrozenModel` (models.py:11-12) with `AwareDatetime`. Use a private pydantic model of the vendor JSON inside `t3.py` (`extra="ignore"` there, since vendor has many fields), map to core `ThreadState`. Shape mismatch -> `AgentIDEError` (catch `pydantic.ValidationError`, `json.JSONDecodeError`). Status mapping is first-match-wins per P2-D06; no default branch.

`ProjectAlreadyExistsError` in stderr + exit 1 = success (idempotent ensure_project). Evidence strings: `Thread <id> is no longer available.`, `No T3 Code project matches`.

### `clients/github.py` (implements CodeHost)

`create_draft_pr` passes body via `run(..., stdin_text=body)` with `--body-file -`; stdout = URL, validate. `find_pr` via `gh pr list --head <b> --state all --json url`; `PrAlreadyExists` when gh stderr says so. `pr_state` maps `state`/`reviewDecision` (Evidence line 78). Token only via client env `GH_TOKEN`; pass as a secret to `failure_detail`.

### `clients/git.py` (no port, no fake)

Same `run` use, `cwd=worktree`. Rebase conflict is a returned `Conflict(files)`, not an error (P2-D11). `continue_rebase` env gets `GIT_EDITOR=true`. `push` always `--force-with-lease`, lost lease -> `PushRejected(GitError)`. Unexpected failures -> `GitError(failure_detail(...))`. `commit_leftovers(message)`: `git add -A`, commit only if `git status --porcelain` non-empty.

### `clients/telegram.py` (implements Notifier)

No subprocess analog. Use `urllib.request.Request(url, data=json_bytes, headers={"Content-Type": "application/json"})` with `timeout`. Catch `urllib.error.URLError`/`HTTPError`/`TimeoutError`; re-raise `NotifierError(...) from None` with message built WITHOUT the URL (token in path). Apply `redact(text, [token])` to anything echoed. Injectable base URL in ctor for tests. Logger pattern as above.

### `src/code_factory/ports.py`

Analog for error style (process.py:23-38):
```python
class ProcessTimeoutError(ProcessError):
    def __init__(self, command: str, timeout_seconds: float) -> None:
        super().__init__(f"{command} timed out after {timeout_seconds}s")
        self.command = command
```
Typed attrs on exceptions, message in `super().__init__`. Protocols: `AgentIDE` (ensure_project, start_thread, send, show, find_thread), `CodeHost` (create_draft_pr, pr_state, find_pr), `Notifier` (send). Imports only `models`, `status`, stdlib. No vendor names. Hierarchy: `AgentIDEError` > `ThreadBranchTaken`; `CodeHostError` > `PrAlreadyExists`; `NotifierError`.

### `models.py` additions and edits

Analog: models.py itself.
```python
class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TaskKind(StrEnum): ...
```
Use `StrEnum` for `ThreadStatus`/`PrState`, `AwareDatetime` for `last_activity` (as `Task.created_at`, models.py:123). P2-D17 says ThreadSpec/AgentChoice are frozen dataclasses (`from dataclasses import dataclass`; process.py:15 `@dataclass(frozen=True)` is the in-repo example); `Clean | Conflict` also frozen dataclasses. Note models.py is a pure-core module (ARCH-02): no subprocess imports.

Edits: `T3Config` (models.py:144-147) drop `project_id`, make `provider`/`model` optional (`str | None = None`; consider the pair rule via `AgentChoice`). `AlertsConfig.telegram_chat_id` (models.py:174-175) -> `destination: str`. Check `extra="forbid"` on existing factory.yaml fixtures/tests that set `project_id` / `telegram_chat_id` (grep `tests/test_models.py`).

### `operations.py` init

Current (operations.py:96-98):
```python
def init(self, repo_url: str) -> Path:
    config = FactoryConfig(target=TargetConfig(repo_url=repo_url))
    return self.store.initialize(config)
```
Change to `init(self, repo_url: str, checkout: Path)` ; `Operations.__init__(self, store, now)` (operations.py:91-94) gains an `ide: AgentIDE` collaborator. Order: `self.ide.ensure_project(checkout)` first, then `store.initialize`; any `AgentIDEError` propagates, nothing written. Log the decision branch (project ensured). Beware: `tests/factories.py:init_store` (line 69-72) calls `Operations(store, now=...).init(REPO_URL)` and `make_*` helpers; update it to pass a fake from `tests/fakes.py` (central seam; many tests use it). `Operations(` is also constructed in cli.py:318.

### `cli.py`

`build_parser` init (cli.py:73-74): add `init.add_argument("--checkout", required=True, type=Path, ...)`. `handle_init` (127-130) passes `args.checkout`. Composition seam: `main(argv)` builds `Operations(TaskStore(tasks_dir), now=...)` at line 318; add a keyword param, e.g. `main(argv=None, *, build_ide: Callable[[], AgentIDE] = default_ide)`, so tests inject a fake without monkeypatching. Error mapping at 320-327: add `AgentIDEError` to the `except (StoreError, InvalidInputError, IllegalTransitionError)` tuple -> `EXIT_OPERATION_ERROR` (exit 1). `run_cli` in factories.py:106-114 calls `cli.main(list(argv))`; extend with the injected fake.

### `tests/fakes.py`

Analog: `tests/stubs.py` records calls as typed values (Stub.argv/stdin/cwd). Fakes: dataclass with `calls: list[...]` of frozen dataclass call records, plus scripted queue (`deque[ThreadState]`) and raise-on-demand errors. Implement the `ports` Protocols; mypy strict applies to tests.

### Client tests (t3, gh)

Analog: `tests/test_process.py` lines 1-60 and `stubs.make_stub`:
```python
from stubs import make_stub, stub_env, write_script  # tests dir is on sys.path (not a package)

stub = make_stub(tmp_path / "bin", "tool", stdout="out", stderr="err", exit_code=3)
result = run([str(stub.script)], cwd=None, env=stub_env(), timeout=5)
assert stub.argv() == ["a", "b c"]
assert stub.stdin() == "..."
assert stub.cwd() == work.resolve()
```
Client argv prefix = `(str(stub.script),)`. Fixture JSON read from `tests/fixtures/t3/*.json` and passed as `stdout=` (note `make_stub` always returns one fixed output; per-subcommand output needs `write_script` with a `case "$1"` body, see `write_script` stubs.py:9-19).

Redaction test (SEC-01), copy structure of test_process.py:108-130 (`caplog.at_level(logging.INFO, logger=...)`, `assert "SECRET" not in str(vars(record))`) plus `str(exc)` assertion; also scan `tmp_path` task store files.

Git tests: real temp repos via `subprocess`/client with `git init` in `tmp_path` (no analog; use `GIT_*` env pinned, `stub_env()` PATH only plus `GIT_CONFIG_GLOBAL=/dev/null`, user.name/email).

### Telegram test
No analog: `http.server.HTTPServer(("127.0.0.1", 0), Handler)` in a thread, record request body, assert JSON `{"chat_id","text"}` and path `/bot<token>/sendMessage`; error case asserts token absent from `str(NotifierError)`.

### `tests/test_architecture.py`

Reuse `imported_modules(source)` (lines 22-30) and `LIFECYCLE_IMPORT_ALLOWLIST` style (lines 8-15) to add `PORTS_IMPORT_ALLOWLIST = {"code_factory.models","code_factory.status","dataclasses","typing","collections.abc",...}`; `NAME_EXEMPT_DIRS = {"clients"}` (line 18) already exempts clients from stage-id AST rule. Existing tests: `test_lifecycle_imports_only_allowlisted_modules` is the template.

### `pyproject.toml` contracts

Existing ARCH-03 contracts (126-151) already cover independence, clients forbidden app layers, models/lifecycle not importing `clients`/`process`. Remaining edits: add `code_factory.ports` to the ARCH-02 `source_modules` list (104-113); add `code_factory.ports` to the "models and lifecycle import neither clients nor process" source list (142-151); consider adding `code_factory.clients` forbidding `code_factory.task_store`, `pipeline`, `reports` (ARCH-03 as written lists only lifecycle/tick/operations/cli; `tick` does not exist yet). `include_external_packages = true` allows forbidding `subprocess`/`urllib` for core modules (see list at 114-124).

### Smoke test
`pytestmark = pytest.mark.smoke` (marker declared pyproject.toml:74; default `-m 'not smoke'` addopts line 73). Uses `docker exec factory t3 ...` as the argv prefix `("docker","exec","factory","t3")` through `T3Client`. Bounded poll loop; always remove project in `finally` with `t3 project remove <path> --force`.

## Shared Patterns

### Redaction + logging
**Source:** `src/code_factory/process.py:94-102, 78-85`. **Apply to:** every client, every error message.
```python
def failure_detail(result, secrets):
    text = result.stderr.strip() or result.stdout.strip() or NO_OUTPUT
    return redact(text, secrets)[:MAX_DETAIL_CHARS]
```

### Typed expected outcomes vs errors
Results as frozen dataclasses (rebase `Clean|Conflict`, `ProcessResult` at process.py:15-20); errors only for unexpected. Replay-safe lookups (`find_thread`, `find_pr`, `rebase_in_progress`) before create.

### Composition-boundary injection
**Source:** `cli.py:318` + `Operations.__init__` (operations.py:91-94). Collaborators passed explicitly; no monkeypatching of subprocess.

### Exit code mapping
**Source:** `cli.py:320-327`: domain errors printed `code-factory: {error}` to stderr, `EXIT_OPERATION_ERROR`.

### Test CLI harness
**Source:** `tests/factories.py:106-114` `run_cli(capsys, *argv)` returns `(code, out, err)`; `snapshot_store(root)` (98-103) to assert "nothing written" when T3 fails (P2-D01).

## No Analog Found

| File | Role | Reason |
|---|---|---|
| `tests/fixtures/{t3,gh}/*` | fixtures | none exist; build from CONTEXT Evidence (lines 73-78), trimmed, no secrets |
| `clients/telegram.py` HTTP + test server | client | no HTTP code in repo; use stdlib `urllib.request`, `http.server` |
| shared fake/real contract tests | test | none; optional per planner |
| `GitClient` real-repo tests | test | no git-based tests yet |

## Metadata

**Analog search scope:** `src/code_factory/`, `tests/`, `pyproject.toml`, `Makefile`
**Files scanned:** ~15 read in full or in range
**Pattern extraction date:** 2026-11-09
