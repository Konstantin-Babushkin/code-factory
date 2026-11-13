# T-0011 plan — static HTML dashboard (L30)

Spec: `.code-factory/T-0011/spec.md`. Every step ends with its check; run `make verify`
before each commit. One commit per step group noted below (Conventional Commits).

## Step 1 — pure render module `src/code_factory/dashboard.py`

Files: `src/code_factory/dashboard.py` (new), `tests/test_dashboard.py` (new).
Do NOT touch `pyproject.toml` (spec check 6 requires a zero diff there, so the module
is not added to the ARCH-02 import-linter list; it stays pure by construction: imports
only `html`, `datetime`, `dataclasses`, `collections.abc`, `models`, `status`, `lifecycle`).

- `@dataclass(frozen=True) class DashboardRow`: `task: Task`, `gate_kind: StageKind | None`,
  `entered_at: datetime`.
- `@dataclass(frozen=True) class UnreadableRow`: `name: str`, `message: str`.
- `REFRESH_SECONDS = 30`, `DASHBOARD_FILE = "dashboard.html"` lives in task_store (step 2).
- `def render_dashboard(rows: Sequence[DashboardRow], unreadable: Sequence[UnreadableRow], now: datetime) -> str`.
  Helpers, each one job: `duration_text(delta: timedelta) -> str` (`45s`, `12m`,
  `3h 05m`, `2d 4h`; negative -> `0s`), `status_text(row)` (`waiting (human)` when
  `gate_kind` set, else `status.value`), `thread_cell(task)` (empty if
  `task.thread_id is None`, else `thread_title(task.id, task.stage or task.status.value,
  task.title, is_failed=task.status is Status.FAILED)`), `pr_cell(url)` (empty if None;
  `<a href=...>` only if it starts with `http://`/`https://`, link text `#<n>` from a
  trailing `/pull/<n>`, else the URL; otherwise escaped text), `_cell(text)` =
  `<td>{html.escape(text, quote=True)}</td>`.
- Page: `<!doctype html>`, `<meta charset="utf-8">`,
  `<meta http-equiv="refresh" content="30">`, `<title>code-factory tasks</title>`,
  inline `<style>`, `rendered at {now.astimezone(UTC).isoformat()}`, table header
  `id stage status time in stage attempt last error thread PR`, one `<tr>` per row
  (stage `-` when None), a `<tr><td colspan="8">no tasks</td></tr>` when rows are empty,
  and a second table "unreadable" (name, message, status `UNREADABLE_TASK_STATUS.value`)
  only when `unreadable` is non-empty. No `<script>`.
- Tests (`tests/test_dashboard.py`), one parametrized table with these ids:
  `empty_store` (contains "no tasks", meta refresh, no `<script`), `waiting_gate`
  (task waiting at a human gate -> `waiting (human)`; time-in-stage from `entered_at`),
  `failed_task` (status failed, last error shown, thread title contains `FAILED_MARK`),
  `done_task` (stage `-`, PR link `#7` with href); plus `test_escapes_title_and_error`
  (title `<b>x</b>` and error `a<script>&"` appear only as `&lt;b&gt;`/`&lt;script&gt;&amp;&quot;`,
  raw `<script` absent) and `test_duration_text` table, `test_non_http_pr_url_is_not_a_link`,
  `test_unreadable_rows_listed`. Build tasks with `tests/factories.make_task`.

Check: `uv run pytest tests/test_dashboard.py -v 2>&1 | grep -E PASSED | grep -cE "empty_store|waiting_gate|failed_task|done_task|escap"` -> `>= 5`;
`uv run lint-imports` passes.

Commit: `feat(dashboard): pure HTML render of task lifecycle (L30)`.

## Step 2 — tick writes `dashboard.html`

Files: `src/code_factory/task_store.py`, `src/code_factory/tick.py`,
`tests/test_tick_dashboard.py` (new).

- `task_store.py`: `DASHBOARD_FILE = "dashboard.html"`;
  `TaskStore.write_dashboard(self, text: str) -> None` ->
  `write_text_atomic(self.tasks_dir / DASHBOARD_FILE, text)`.
- `tick.py`:
  - `Tick._run_locked`: after `self._flush_thread_updates()`, call
    `self._write_dashboard()` (still inside the lock, so not on STOP or gsd refusal).
  - `_write_dashboard(self) -> None`: `try: self.store.write_dashboard(self._dashboard_html())`
    `except Exception: logger.exception("dashboard write failed")` (the precedent is
    `_isolated` in tick.py; comment the *why*: the page is not task state, L30/L03).
    On success `logger.debug("dashboard written", extra={"tasks": n})`.
  - `_dashboard_html(self) -> str`: `loaded = self.store.load_tasks()`; rows =
    `[DashboardRow(task, waiting_gate_kind(task, loaded.pipelines[task.id]), self._entered_at(task)) ...]`;
    unreadable = `[UnreadableRow(e.path.name, e.message) for e in loaded.errors]`;
    `return render_dashboard(rows, unreadable, self.now())`.
  - `_entered_at(self, task) -> datetime`: last `JournalEntry.at` from
    `self.store.read_journal(task.id)`, or `task.created_at` when the journal is empty;
    on `StoreError` log warning `"dashboard journal unreadable"` (task_id, reason) and
    return `task.created_at`.
  - Import `render_dashboard` as a module attribute (`from code_factory.dashboard import ...`)
    so tests can monkeypatch `code_factory.tick.render_dashboard`.
- Tests (`tests/test_tick_dashboard.py`, Rig from `tests/tick_harness.py`):
  - `test_tick_writes_dashboard`: seed a task, run tick -> `dashboard.html` exists in
    `rig.store.tasks_dir`, contains the task id.
  - `test_tick_survives_dashboard_render_failure`: monkeypatch
    `code_factory.tick.render_dashboard` to raise `RuntimeError`; snapshot
    `task.yaml` bytes after a first normal tick that leaves the task idle (or compare
    with an identical rig run without the patch); run tick -> returns a `TickReport`,
    no exception, `task.yaml` bytes equal the unpatched run's, no `dashboard.html`,
    `caplog` has `"dashboard write failed"`.
  - `test_tick_survives_dashboard_write_failure`: monkeypatch
    `TaskStore.write_dashboard` to raise `OSError` -> same assertions.
  - `test_tick_dashboard_falls_back_when_journal_unreadable`: break one task's
    `journal.jsonl` -> page still written, warning logged.
  - Simplest way to prove "task.yaml untouched by the dashboard step": run the
    patched and unpatched scenario on two rigs with the same seed and clock and compare
    `task.yaml` bytes (`factories.snapshot_store` if it fits).

Check: `uv run pytest tests -k "dashboard and (render_fail or write_fail)" -v 2>&1 | tail -1`
and `uv run pytest tests -k "dashboard and tick_writes" -v 2>&1 | tail -1` -> `passed`.

Commit: `feat(tick): write dashboard.html at the end of each tick (L30)`.

## Step 3 — read-only server + CLI command

Files: `src/code_factory/dashboard_server.py` (new, NOT in ARCH-02 — it imports
`http.server`), `src/code_factory/cli.py`, `tests/test_dashboard_server.py` (new).

- `dashboard_server.py`:
  - `DEFAULT_HOST = "127.0.0.1"`, `DEFAULT_PORT = 7332`.
  - `def handler_for(page: Path) -> type[BaseHTTPRequestHandler]`: class with
    `do_GET`/`do_HEAD` -> `_respond(include_body)`; path check
    `urlsplit(self.path).path == "/"` (query string allowed); else `send_error(404)`.
    File read per request (`page.read_bytes()`); `FileNotFoundError` -> 503 text
    `"dashboard not rendered yet"`. 200 with `Content-Type: text/html; charset=utf-8`,
    `Content-Length`, `Cache-Control: no-store`. `do_POST`/`do_PUT`/`do_DELETE`/`do_PATCH`
    -> `send_error(405)`. `log_message` routes to the module logger (info) instead of
    stderr.
  - `def make_server(page: Path, host: str, port: int) -> ThreadingHTTPServer`.
  - `def serve(page: Path, host: str, port: int) -> None`: make server, log
    `"dashboard serving"` (host, port, path), `serve_forever()`; `KeyboardInterrupt`
    closes it.
- `cli.py`: `dashboard = commands.add_parser("dashboard", help="serve dashboard.html read-only")`,
  `--host` (default `DEFAULT_HOST`), `--port` (`positive_int`, default `DEFAULT_PORT`).
  In `main`, after `tasks_dir` resolution and before building `Operations`/T3 client:
  `if args.command == "dashboard": serve(tasks_dir / DASHBOARD_FILE, args.host, args.port); return EXIT_OK`.
  No `factory.yaml` needed. `OSError` on bind -> stderr message + `EXIT_OPERATION_ERROR`.
- Tests: start `make_server(tmp/dashboard.html, "127.0.0.1", 0)` in a thread, use
  `http.client` against `server.server_address`:
  `test_root_returns_dashboard` (200, body equals file, content type html),
  `test_other_paths_not_found` parametrized `/dashboard.html`, `/task.yaml`,
  `/../task.yaml`, `/x` -> 404, `test_missing_file_is_503`, `test_post_is_rejected`
  (405), `test_root_with_query_returns_dashboard`. Shutdown in a fixture finalizer.
  A CLI test that `main(["--tasks-dir", d, "dashboard", "--port", "0"])` is not needed
  (blocks); covered by the live smoke check.

Check: `uv run pytest tests/test_dashboard_server.py -v 2>&1 | grep -E PASSED | grep -cE "root|not_found"` -> `>= 2`;
live smoke check 10 of the spec -> `200 404`.

Commit: `feat(dashboard): serve dashboard.html read-only on port 7332 (L30)`.

## Step 4 — container wiring

Files: `infra/factory/start-dashboard.sh` (new, `chmod +x`), `infra/factory/entrypoint.sh`,
`infra/factory/Dockerfile`, `infra/factory/compose.yaml`,
`tests/test_infra_dashboard_start.py` (new, mirrors `tests/test_infra_daemon_start.py`).

- `start-dashboard.sh`:
  ```sh
  #!/bin/sh
  set -eu
  # The dashboard reads one file; it never needs a token (L30).
  unset CLAUDE_CODE_OAUTH_TOKEN TELEGRAM_BOT_TOKEN GH_TOKEN GITHUB_TOKEN
  if [ -z "${CODE_FACTORY_TASKS_DIR:-}" ]; then echo "factory-dashboard: CODE_FACTORY_TASKS_DIR is not set; dashboard not started" >&2; exit 0; fi
  if ! command -v code-factory >/dev/null 2>&1; then echo "factory-dashboard: code-factory is not installed; dashboard not started" >&2; exit 0; fi
  exec code-factory dashboard --host 0.0.0.0 --port 7332
  ```
  No reference to `run/secrets`.
- `entrypoint.sh`: add `factory-dashboard &` at column 0 next to `factory-daemon &`,
  with a one-line comment. Placement after the `CLAUDE_CODE_OAUTH_TOKEN` export is fine
  because the script unsets it.
- `Dockerfile`: `COPY --chown=factory:factory infra/factory/start-dashboard.sh /usr/local/bin/factory-dashboard`
  next to the factory-daemon COPY; `EXPOSE 7331 7332`.
- `compose.yaml`: under `ports:` add `- "127.0.0.1:7332:7332"`.
- Tests: with a stub `code-factory` on PATH that records argv and env names, assert
  (a) argv is `dashboard --host 0.0.0.0 --port 7332`, (b) none of the four token vars
  is in its env even when set in the caller's env, (c) unset `CODE_FACTORY_TASKS_DIR`
  -> exit 0, not started; (d) entrypoint contains `factory-dashboard &`.

Check: spec checks 7 and 8 (`1`; `1`,`1`,`0`); `uv run pytest tests/test_infra_dashboard_start.py`.

Commit: `feat(infra): start the dashboard server beside factory-daemon (L30)`.

## Step 5 — docs

Files: `docs/guides/factory-container.md`, `docs/architecture/overview.md`,
`docs/ideas/2026-11-12-static-dashboard.md` (+ `docs/ideas/INDEX.md` row) if the ideas
convention marks shipped ideas, `docs/architecture/decision_log.md` (L30 implementation
note only if the file has that convention, e.g. like L29's "implementation notes").

- Guide "Dashboard" section: open `http://127.0.0.1:7332/` in a host browser or a T3
  preview tab; refreshes every 30 s; rewritten by each tick; `503` = no tick yet;
  served from `<tasks_dir>/dashboard.html`; port only on host localhost; how to check
  the process: `docker exec factory pgrep -af "code-factory dashboard"`.
- Overview: one line for `dashboard.py` (pure render) and `dashboard_server.py` /
  the `factory-dashboard` process.

Check: `grep -c 'http://127.0.0.1:7332' docs/guides/factory-container.md` -> `>= 1`.

Commit: `docs(dashboard): how to open the task dashboard (L30)`.

## Step 6 — final gate

- `git diff --stat $(git merge-base main HEAD) -- pyproject.toml uv.lock | wc -l` -> `0`.
- `make verify 2>&1 | tail -1` -> `passed`, no `failed`/`error`.
- Run all 11 spec checks and paste results into the implementation report.

## Rollback

All new behaviour is additive: revert the commits. The tick step only writes
`dashboard.html`; deleting the file and reverting `tick.py` restores the old tick.
No task-state schema change, no migration.
