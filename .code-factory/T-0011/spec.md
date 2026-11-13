# T-0011 — Static HTML dashboard of task lifecycle (L30)

Spec source: decision L30 (`docs/architecture/decision_log.md`), idea
`docs/ideas/2026-11-12-static-dashboard.md`, thread titles from L29.

## Goal

At the end of every tick, `tick` writes `<tasks_dir>/dashboard.html`: one static page,
no JS, no external assets, that lists every task with id, stage, status, time in
stage, attempt, last error, thread title and PR link, and reloads itself with a meta
refresh. A stdlib `http.server` inside the factory container serves only that file,
read-only, on port 7332, published as `127.0.0.1:7332` on the host. The dashboard is
not task state: a failing render or write is logged and the tick finishes normally.

## Design (grounded in the current code)

### 1. Render function — new module `src/code_factory/dashboard.py`

- Pure function, no I/O, no clock:
  `render_dashboard(rows: Sequence[DashboardRow], errors: Sequence[TaskLoadError], now: datetime) -> str`
  (exact signature may differ; it must take `now` as an argument and return `str`).
- Input is the same data as `code-factory status --json`: `Operations.status()` /
  `TaskStore.load_tasks()` (`LoadedTasks.tasks`, `.pipelines`, `.errors`).
  The I/O step that builds rows (reads journals) lives outside the pure function.
- One `<tr>` per task, ordered as `load_tasks()` returns them. Columns, in order:
  1. **id** — `task.id`.
  2. **stage** — `task.stage`, or `-` when `None` (done/cancelled).
  3. **status** — `task.status.value`; for `waiting` append the gate kind from
     `waiting_gate_kind(task, pipeline)` when it is not `None` (e.g. `waiting (human)`;
     reuse the same function `status --json` uses for `waiting_gate_kind`).
  4. **time in stage** — `now - entered_at`, where `entered_at` is the `at` of the
     last entry in the task's `journal.jsonl` (`TaskStore.read_journal`), or
     `task.created_at` when the journal is empty or unreadable. Shown as a compact
     duration (`45s`, `12m`, `3h 05m`, `2d 4h`; exact format is the implementer's,
     table-tested).
  5. **attempt** — `task.attempt`.
  6. **last error** — `task.last_error`, empty cell when `None`.
  7. **thread title** — `thread_title(task.id, task.stage or task.status.value,
     task.title, is_failed=task.status is Status.FAILED)` from `models.py`, i.e. the
     title L29 sets for the current position. Empty cell when `task.thread_id` is `None`.
  8. **PR** — `<a href="{pr_url}">` with link text the PR URL or `#<number>`; empty
     cell when `task.pr_url` is `None`.
- Unreadable task dirs (`LoadedTasks.errors`) get their own row or a separate small
  table: path name + message, status `unreadable` (`UNREADABLE_TASK_STATUS`).
- Every value inserted into the page goes through `html.escape(value, quote=True)`
  (titles, errors, stage names, URLs in `href`). Only `http://`/`https://` PR URLs
  become links; anything else is shown as escaped text.
- Page shell: `<!doctype html>`, `<meta charset="utf-8">`,
  `<meta http-equiv="refresh" content="30">`, a `<title>`, inline `<style>` only,
  a "rendered at <now ISO UTC>" line. No `<script>`, no `src=`/`href=` to any
  external host except the PR links themselves.
- Empty store: the page still renders the table header and a "no tasks" row.

### 2. Write from tick — `src/code_factory/tick.py`

- New constant `DASHBOARD_FILE = "dashboard.html"` in `task_store.py` and a
  `TaskStore.write_dashboard(html: str) -> None` that uses the existing
  `write_text_atomic` (temp file + rename).
- In `Tick._run_locked`, after `_flush_thread_updates()`, call a new
  `_write_dashboard()` step: load tasks, read journals, render with `self.now()`,
  write. Not called when the tick is stopped (STOP file) or refused (gsd pin).
- Any exception raised by building rows, rendering or writing is caught in that one
  step, logged with `logger.exception("dashboard write failed", extra={...})`, and
  swallowed. The step never writes `task.yaml`, the journal or the thread outbox,
  and the `TickReport` and exit code are the same as without the step.
  A journal that fails to read for one task falls back to `created_at` for that row
  (log at warning) rather than failing the whole page.

### 3. Server — new module `src/code_factory/dashboard_server.py` + CLI command

- `BaseHTTPRequestHandler` subclass on `http.server.ThreadingHTTPServer`.
- `GET /` (and `HEAD /`): reads `<tasks_dir>/dashboard.html` on every request,
  returns `200`, `Content-Type: text/html; charset=utf-8`. If the file does not exist
  yet, returns `503` with a short plain-text body ("dashboard not rendered yet").
- Any other path (including `/dashboard.html`, `/../task.yaml`, `/?x=1` is allowed to
  count as `/` or not — implementer's choice, tested) returns `404`.
- Any method other than GET/HEAD returns `405` (the stdlib default `501` is also
  acceptable). The server never writes a file.
- CLI: `code-factory dashboard [--host HOST] [--port PORT]`, defaults
  `--host 127.0.0.1 --port 7332`, using the global `--tasks-dir` /
  `CODE_FACTORY_TASKS_DIR` resolution like every other command. Does not require
  `factory.yaml` to start. Logs one line on start (host, port, file path).

### 4. Container wiring

- New `infra/factory/start-dashboard.sh`, installed by the Dockerfile as
  `/usr/local/bin/factory-dashboard` (same pattern as `start-daemon.sh` ->
  `factory-daemon`). It `unset`s `CLAUDE_CODE_OAUTH_TOKEN`, `TELEGRAM_BOT_TOKEN`,
  `GH_TOKEN` and `GITHUB_TOKEN`, exits 0 with a stderr message when
  `CODE_FACTORY_TASKS_DIR` is unset or `code-factory` is missing, then
  `exec code-factory dashboard --host 0.0.0.0 --port 7332`. It never reads
  `/run/secrets`.
- `infra/factory/entrypoint.sh` starts `factory-dashboard &` beside
  `factory-daemon &`.
- `infra/factory/Dockerfile`: `EXPOSE 7331 7332` (or a second `EXPOSE 7332`).
- `infra/factory/compose.yaml`: `ports:` gains `"127.0.0.1:7332:7332"`.

### 5. Docs

- `docs/guides/factory-container.md`: a short "Dashboard" section — open
  `http://127.0.0.1:7332/` in a host browser or a T3 preview tab; it refreshes every
  30 s and is rewritten each tick; 503 means no tick has run yet.
- `docs/architecture/overview.md`: one line for the dashboard if the overview lists
  modules/processes (implementer checks).

## Non-goals

- No JS, no charts, no sorting/filtering, no per-task detail pages, no links into T3
  threads (T3 has no stable thread URL for a browser).
- No auth, no LAN/tunnel exposure, no TLS (L30 "Not chosen").
- No new task-state field (e.g. `stage_entered_at`); time in stage comes from the
  journal.
- No `status --watch`, Grafana or Prometheus.
- No new runtime or dev dependency.
- The daemon does not supervise or restart the server; if it dies, the container
  restart brings it back.

## Acceptance checks

All commands run from the repository root of the implementation worktree.

1. Render table tests exist and pass:
   `uv run pytest tests/test_dashboard.py -v 2>&1 | grep -E "PASSED" | grep -cE "empty_store|waiting_gate|failed_task|done_task|escap"`
   -> expected: a number `>= 5` (one passing test id per case: empty store, waiting
   gate, failed task, done task, HTML-escaping of title and last error).
2. The escaping test proves raw markup never reaches the page:
   `uv run pytest tests/test_dashboard.py -k escap -v 2>&1 | tail -1`
   -> expected: a line containing `passed` and not containing `failed`.
3. A failing render does not fail the tick and leaves task.yaml untouched:
   `uv run pytest tests -k "dashboard and (render_fail or write_fail)" -v 2>&1 | tail -1`
   -> expected: a line containing `passed` (at least `1 passed`) and not containing
   `failed` or `no tests ran`. The test makes render (or write) raise, runs a tick,
   and asserts the tick returns a normal report and `task.yaml` bytes are unchanged.
   Test name must contain `dashboard` (module or function) and `render_fail` or
   `write_fail`, e.g. `test_tick_survives_dashboard_render_failure`.
4. Tick writes the file: `uv run pytest tests -k "dashboard and tick_writes" -v 2>&1 | tail -1`
   -> expected: a line containing `passed` and not containing `failed` or `no tests ran`.
   Test name e.g. `test_tick_writes_dashboard` (asserts the file exists, contains each
   task id, and `task.yaml` is unchanged by the write).
5. Server serves `/` and 404s everything else:
   `uv run pytest tests/test_dashboard_server.py -v 2>&1 | grep -E "PASSED" | grep -cE "root|not_found"`
   -> expected: a number `>= 2`.
6. No new dependency:
   `git diff --stat $(git merge-base main HEAD) -- pyproject.toml uv.lock | wc -l`
   -> expected: `0`.
7. Port published on host localhost only:
   `grep -c '"127.0.0.1:7332:7332"' infra/factory/compose.yaml`
   -> expected: `1`.
8. Server started beside the daemon, without secrets:
   `grep -c '^factory-dashboard &' infra/factory/entrypoint.sh; grep -c 'unset .*CLAUDE_CODE_OAUTH_TOKEN' infra/factory/start-dashboard.sh; grep -c 'run/secrets' infra/factory/start-dashboard.sh`
   -> expected: three lines `1`, `1`, `0`.
9. Docs tell the operator how to open it:
   `grep -c 'http://127.0.0.1:7332' docs/guides/factory-container.md`
   -> expected: a number `>= 1`.
10. Live smoke of the CLI server (no container needed):
    `d=$(mktemp -d) && printf '<p>hi</p>' > "$d/dashboard.html" && (timeout 15 uv run code-factory --tasks-dir "$d" dashboard --port 17332 >/dev/null 2>&1 &) && sleep 5 && curl -s -o /dev/null -w '%{http_code} ' http://127.0.0.1:17332/ ; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:17332/task.yaml`
    -> expected: output line `200 404` (the server exits by itself after 15 s).
11. The gate: `make verify 2>&1 | tail -1`
    -> expected: a pytest summary line containing `passed` and not containing `failed`
    or `error`.

## Open questions

None blocking. Choices made here that a reviewer may want to override:
- Refresh interval 30 s (ticks run every few minutes; 30 s keeps the page fresh
  without load).
- Time in stage from the last journal entry, not a new task field.
- Thread title is recomputed with `thread_title()` from the current task, not read
  from T3 or the outbox (no T3 call during render).
- Missing file -> 503, not 404, so "not rendered yet" is distinguishable from
  "wrong path".
