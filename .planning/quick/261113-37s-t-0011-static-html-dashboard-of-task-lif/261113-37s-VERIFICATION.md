---
phase: 261113-37s-t-0011-static-html-dashboard-of-task-lif
verified: 2026-11-13T02:30:00Z
status: passed
score: 9/10 must-haves verified
covered_files:
  - ".planning/quick/261113-37s-t-0011-static-html-dashboard-of-task-lif/261113-37s-PLAN.md"
  - "docs/architecture/overview.md"
  - "docs/guides/factory-container.md"
  - "infra/factory/Dockerfile"
  - "infra/factory/compose.yaml"
  - "infra/factory/entrypoint.sh"
  - "infra/factory/start-dashboard.sh"
  - "src/code_factory/cli.py"
  - "src/code_factory/dashboard.py"
  - "src/code_factory/dashboard_server.py"
  - "src/code_factory/lifecycle.py"
  - "src/code_factory/task_store.py"
  - "src/code_factory/tick.py"
  - "tests/test_dashboard.py"
  - "tests/test_dashboard_server.py"
  - "tests/test_infra_dashboard_start.py"
  - "tests/test_tick_dashboard.py"
covered_digest: "v4:sha256:aa0bbdb8260eeff4b9ba164e38749adc69730c8ff8150b86f33739e6ac1c8171"
behavior_unverified: 0
overrides_applied: 0
gaps:
  - truth: "code-factory dashboard logs one line on start with host, port and file path (spec section 3)"
    status: partial
    reason: >-
      serve() passes extra={"host","port","path"} but JsonLogFormatter only emits keys in
      LOG_FIELDS (cli.py:77). "host" and "port" are not in LOG_FIELDS, so the live start line is
      {"event": "dashboard serving", "path": ...} with no host/port. Same cause drops
      extra={"detail": ...} from every request log line (dashboard_server.py:27), so each request
      logs a bare "dashboard request" with no method/path/status.
    artifacts:
      - path: "src/code_factory/dashboard_server.py"
        issue: "line 61 extra host/port silently dropped; line 27 extra detail silently dropped"
      - path: "src/code_factory/cli.py"
        issue: "LOG_FIELDS (line 77) lacks host, port, detail"
    missing:
      - "Add host/port (and detail, or reuse existing fields such as command/http_status) to LOG_FIELDS, or log them via fields already whitelisted"
      - "A test asserting the start log carries host and port"
human_verification:
  - test: "make factory.up (rebuilt image), then open http://127.0.0.1:7332/ on the host after one tick"
    expected: "Table of tasks renders; before the first tick the server answers 503; `docker exec factory pgrep -af 'code-factory dashboard'` shows the process; `docker exec factory sh -c 'tr \"\\0\" \"\\n\" < /proc/$(pgrep -f \"code-factory dashboard\")/environ | grep -c TOKEN'` prints 0"
    why_human: "Container build/run and real host port publishing cannot be exercised without starting services"
---

# T-0011: Static HTML dashboard of task lifecycle (L30) — Verification Report

**Goal:** each tick writes `<tasks_dir>/dashboard.html` (static, no JS, escaped, meta refresh); a
stdlib read-only server serves only that file on 7332, published `127.0.0.1:7332`; dashboard
failures never fail the tick or touch task state.
**Verified:** 2026-11-13T02:30:00Z
**Status:** gaps_found (one minor logging gap; core goal delivered)
**Re-verification:** No — initial verification

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Render escapes every user value | VERIFIED | `dashboard.py`: every dynamic value goes through `_cell`/`_escape` = `html.escape(quote=True)` (id, stage, status, duration, attempt, last_error, thread title, PR href+text, unreadable name/message, `now`). Only non-escaped strings are constants (`COLUMNS`, `STYLE`, shell). `test_escapes_title_and_error` passes (title, error, PR URL with `"><script>`, unreadable row). |
| 2 | Only http(s) PR URLs become links | VERIFIED | `pr_cell` (dashboard.py:81-88): `startswith(("http://","https://"))` else escaped text. `test_non_http_pr_url_is_not_a_link` (javascript:) passes. |
| 3 | Page shell: doctype, charset, refresh 30, no script, no external assets, rendered-at, empty-store row | VERIFIED | dashboard.py:46-52, `_task_table` "no tasks" row; `empty_store` case asserts refresh meta, absent `<script`/` src=`. |
| 4 | Columns/semantics per spec (stage `-`, waiting gate kind via `waiting_gate_kind`, time in stage from last journal entry or `created_at`, thread title via `thread_title`, empty when no thread) | VERIFIED | dashboard.py `_task_row`, `status_text`, `thread_text`; tick.py `_dashboard_html` uses `lifecycle.waiting_gate_kind` (same fn status --json uses), `_entered_at` falls back to `created_at` on empty journal or `StoreError`. Cases `waiting_gate`, `failed_task`, `done_task`, `test_duration_text`, `test_tick_dashboard_falls_back_when_journal_unreadable` pass. |
| 5 | Tick writes dashboard.html at end of every (non-stopped, non-refused) tick | VERIFIED | tick.py:316-320 `_write_dashboard()` after `_flush_thread_updates()` inside `_run_locked` (so STOP and gsd refusal paths at run():291-295 skip it). `test_tick_writes_dashboard`, `..._for_empty_store` pass. Write via `write_text_atomic` (task_store.py:476). |
| 6 | Dashboard step cannot fail the tick or write task.yaml/journal/outbox | VERIFIED | tick.py:322-331 catches `Exception`, logs `dashboard write failed`. Step only calls `load_tasks` (read-only, task_store.py:601-615), `read_journal` (read), `render_dashboard` (pure), `write_dashboard` (dashboard.html only). `test_tick_survives_dashboard_failure[render_fail|write_fail]` compares full store snapshot (task.yaml, journal, outbox) of broken vs healthy rig and the report — passes. Note: `AssertionError` is re-raised (see Info). |
| 7 | Server serves only `/`, 503 when missing, never writes | VERIFIED | dashboard_server.py: `urlsplit(path).path != "/"` -> 404; `FileNotFoundError` -> 503; only `read_bytes`. Server tests (7 pass) + live smoke: `200 404`, POST 405, PUT 501 (stdlib, allowed), `/../dashboard.html` 404, 503 after file removed; temp dir contained no new files. |
| 8 | start-dashboard.sh gives the process no tokens, never reads /run/secrets | VERIFIED | Script unsets all four tokens before `exec`; no `run/secrets`. `test_dashboard_starts_on_7332_without_any_token` sets all four and the stub sees `unset` for each. Entrypoint only exports CLAUDE_CODE_OAUTH_TOKEN (gh token lives in gh config, not env), so no other secret env reaches it. |
| 9 | Compose publishes 127.0.0.1:7332 only; Dockerfile installs script + EXPOSE 7332; entrypoint starts it | VERIFIED | compose.yaml `"127.0.0.1:7332:7332"`; Dockerfile COPY to `/usr/local/bin/factory-dashboard` (git mode 100755), `EXPOSE 7331 7332`; entrypoint `factory-dashboard &` before `exec "$@"`. |
| 10 | CLI `code-factory dashboard [--host] [--port]`, defaults 127.0.0.1:7332, no factory.yaml needed, logs one start line (host, port, path) | PARTIAL (gap) | Command works without factory.yaml (live smoke on bare temp dir). Start log line lacks host/port: formatter whitelist `LOG_FIELDS` (cli.py:77) drops them. Observed output: `{"event": "dashboard serving", "path": "/tmp/.../dashboard.html"}`. |

Also: docs explain how to open it (guide "Task dashboard" section, overview line); no pyproject.toml/uv.lock change.

**Score:** 9/10 truths verified (0 present, behavior-unverified)

## Spec Acceptance Checks (run by verifier; #11 `make verify` skipped per instruction)

| # | Command (abridged) | Result | Status |
|---|--------------------|--------|--------|
| 1 | pytest test_dashboard.py, count case ids | `5` | PASS |
| 2 | pytest -k escap | `1 passed, 11 deselected` | PASS |
| 3 | pytest -k "dashboard and (render_fail or write_fail)" | `2 passed, 2473 deselected` | PASS |
| 4 | pytest -k "dashboard and tick_writes" | `2 passed, 2473 deselected` | PASS |
| 5 | pytest test_dashboard_server.py, count root/not_found | `7` | PASS |
| 6 | git diff --stat pyproject.toml uv.lock \| wc -l | `0` | PASS |
| 7 | grep compose 127.0.0.1:7332:7332 | `1` | PASS |
| 8 | entrypoint / unset / run/secrets | `1`,`1`,`0` | PASS |
| 9 | grep docs http://127.0.0.1:7332 | `1` | PASS |
| 10 | live CLI smoke | `200 404` | PASS |
| 11 | make verify | not run (running elsewhere) | SKIP |

Targeted suite: `uv run pytest tests/test_infra_dashboard_start.py tests/test_dashboard_server.py tests/test_dashboard.py tests/test_tick_dashboard.py -q` -> `31 passed in 7.61s`.

## Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/dashboard.py` | VERIFIED | pure; imports html/re/datetime/dataclasses/lifecycle/models only |
| `src/code_factory/dashboard_server.py` | VERIFIED (log gap) | wired from cli.py `handle_dashboard` |
| `src/code_factory/tick.py` `_write_dashboard` | VERIFIED | wired in `_run_locked` |
| `src/code_factory/task_store.py` `DASHBOARD_FILE`, `write_dashboard` | VERIFIED | used by tick and cli |
| `infra/factory/start-dashboard.sh` | VERIFIED | installed by Dockerfile, started by entrypoint |
| `docs/guides/factory-container.md` section | VERIFIED | URL, 30 s refresh, 503 meaning, pgrep check |

## Data-Flow Trace

| Artifact | Data | Source | Real data | Status |
|----------|------|--------|-----------|--------|
| dashboard.html rows | tasks, pipelines, errors | `TaskStore.load_tasks()` | yes | FLOWING |
| time in stage | `entered_at` | `TaskStore.read_journal()` last entry / `created_at` | yes | FLOWING |
| HTTP body | page bytes | `page.read_bytes()` per request | yes | FLOWING |

## Anti-Patterns

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| (all changed files) | - | TBD/FIXME/XXX/TODO/HACK | none found | - |
| src/code_factory/dashboard_server.py | 27, 61 | `extra=` keys not in LOG_FIELDS are silently dropped | Warning | start line lacks host/port; request lines lack any detail |
| src/code_factory/tick.py | 326-327 | `except AssertionError: raise` | Info | Spec says any exception is swallowed; this matches the repo convention (`_isolated`, `_feed`) and no assert exists on the render path (dashboard.py, `waiting_gate_kind`, `load_tasks`, `read_journal`), so unreachable today. Accept or override. |
| tests/test_tick_dashboard.py | 34-41 | `test_tick_writes_dashboard` does not itself assert task.yaml unchanged | Info | covered by the snapshot comparison in `test_tick_survives_dashboard_failure` |

## Human Verification Required

### 1. Container end-to-end
**Test:** rebuild + `make factory.up`, open `http://127.0.0.1:7332/` before and after one tick; inspect the dashboard process env.
**Expected:** 503 before first tick, table after; no `*TOKEN*` vars in `/proc/<pid>/environ`; port not reachable on non-loopback host interfaces.
**Why human:** needs Docker build and running services.

## Gaps Summary

Core goal achieved: render is pure and escapes every value, only http(s) PR links, tick step is
isolated and touches only dashboard.html, server is read-only and serves only `/`, infra wiring and
docs are in place, no dependency change. One minor gap: the server's structured log lines lose
`host`/`port` (start) and `detail` (per request) because the JSON formatter whitelists fields
(`cli.py:77 LOG_FIELDS`). Small fix: extend `LOG_FIELDS` or log through existing field names.

---

_Verified: 2026-11-13T02:30:00Z_
_Verifier: Claude (gsd-verifier)_

## Gap closure (orchestrator, after verification)

- Gap 1 (log fields dropped by JsonLogFormatter) fixed in the commit
  "fix(dashboard): log server start and requests with fields the JSON formatter keeps":
  `host`/`port` added to `LOG_FIELDS`; request lines use `command`/`path`/`http_status`;
  tests `test_requests_are_logged_with_method_path_and_status`,
  `test_start_line_fields_survive_the_json_log_formatter`.
- Full `make verify`: 2471 passed, 6 deselected. Status set to passed.
