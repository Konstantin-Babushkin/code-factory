---
phase: 02
slug: clients
status: draft
nyquist_compliant: true
wave_0_complete: false
created: 2026-11-09
---

# Phase 02 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Contract sources: `02-RESEARCH.md` § Validation Architecture (fixture table with producing commands), `02-CONTEXT.md` success criteria.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (project `uv` env), `smoke` marker deselected in `make verify` |
| **Config file** | `pyproject.toml` (pytest, mypy strict, import-linter contracts ARCH-01..03) |
| **Quick run command** | `uv run pytest -q -m "not smoke" <touched test file>` |
| **Full suite command** | `make verify` |
| **Estimated runtime** | ~60 seconds (to be confirmed on first run) |

---

## Sampling Rate

- **After every task commit:** quick run command on touched tests
- **After every plan wave:** `make verify`
- **Before `/gsd-verify-work`:** `make verify` green
- **Max feedback latency:** 90 seconds

---

## Per-Task Verification Map

One row per task; the command is the task's `<verify>` `<automated>` block. Every task ends with `make verify` except where noted.

| Task | Plan | Wave | Requirement | Test type | Automated command | Status |
|------|------|------|-------------|-----------|-------------------|--------|
| 02-02-T1 | 02-02 | 1 | CLIENT-02 (init, L17), CLIENT-05 | tracer: cli -> operations -> T3Client -> stub `t3` on PATH, plus fake seam | `uv run pytest -q tests/test_init.py tests/test_cli.py tests/test_operator_commands.py tests/test_show_and_tick.py tests/test_lifecycle_command.py && make verify` | ⬜ |
| 02-02-T2 | 02-02 | 1 | CLIENT-05, ARCH-02, ARCH-03 | unit (models), AST guard, import-linter | `uv run pytest -q tests/test_models.py tests/test_architecture.py && uv run lint-imports && make verify` | ⬜ |
| 02-02-T3 | 02-02 | 1 | SEC-01 | unit + stub `t3` env/redaction | `uv run pytest -q tests/test_process.py tests/test_init.py && make verify` | ⬜ |
| 02-03-T1 | 02-03 | 2 | CLIENT-02 | tracer: recorded show fixture -> stub `t3` -> ThreadState | `uv run pytest -q tests/test_t3_client.py && make verify` | ⬜ |
| 02-03-T2 | 02-03 | 2 | CLIENT-02, SEC-01 | stub `t3` mapping table, error mapping, redaction | `uv run pytest -q tests/test_t3_client.py && make verify` | ⬜ |
| 02-03-T3 | 02-03 | 2 | CLIENT-02, CLIENT-05, SEC-01 | multi-call dispatch stub: find/start/send, redaction | `uv run pytest -q tests/test_t3_client.py && make verify` | ⬜ |
| 02-04-T1 | 02-04 | 2 | CLIENT-03 | tracer: recorded `pr view` fixtures -> stub `gh` -> PrState | `uv run pytest -q tests/test_github_client.py && make verify` | ⬜ |
| 02-04-T2 | 02-04 | 2 | CLIENT-03, SEC-01 | stub `gh`: create (stdin body), find, env, redaction | `uv run pytest -q tests/test_github_client.py && make verify` | ⬜ |
| 02-04-T3 | 02-04 | 2 | CLIENT-04, SEC-01 | local `http.server` on 127.0.0.1 | `uv run pytest -q tests/test_telegram_client.py tests/test_github_client.py && make verify` | ⬜ |
| 02-05-T1 | 02-05 | 2 | CLIENT-01 | tracer: real temp repos, clean rebase | `uv run pytest -q tests/test_git_client.py && make verify` | ⬜ |
| 02-05-T2 | 02-05 | 2 | CLIENT-01 | real temp repos: conflict, continue, abort, replay | `uv run pytest -q tests/test_git_client.py && make verify` | ⬜ |
| 02-05-T3 | 02-05 | 2 | CLIENT-01, SEC-01 | real temp repos + stub `git` for redaction | `uv run pytest -q tests/test_git_client.py && make verify` | ⬜ |
| 02-06-T1 | 02-06 | 3 | CLIENT-05, CLIENT-02 | shared contract: fake vs real T3Client + dispatch stub | `uv run pytest -q tests/test_ports_contract.py && make verify` | ⬜ |
| 02-06-T2 | 02-06 | 3 | CLIENT-05, CLIENT-03, CLIENT-04 | shared contract: fake vs stub `gh` / local HTTP | `uv run pytest -q tests/test_ports_contract.py && make verify` | ⬜ |
| 02-07-T1 | 02-07 | 4 | CLIENT-02, CLIENT-01, CLIENT-04 | smoke collection only (paid run is T3, Telegram sends one real message) | `uv run pytest -m smoke --collect-only -q tests/test_smoke_t3.py tests/test_smoke_telegram.py && ... && make verify` | ⬜ |
| 02-07-T2 | 02-07 | 4 | ARCH-03, SEC-01, CLIENT-02 (wording) | docs, CLIENT-02 wording, vendor-leak debt + final gate | `grep -c "^## L23 — Phase 2 client gap resolutions" docs/architecture/decision_log.md && grep -c "find_thread(checkout, branch)" .planning/REQUIREMENTS.md && grep -c "2026-11-09-vendor-leak-guard-not-in-verify.md" docs/tech_debt/INDEX.md && make verify` | ⬜ |
| 02-07-T3 | 02-07 | 4 | CLIENT-02 | manual (operator `make smoke`) | checkpoint:human-verify | ⬜ |

Boundary proof types per client:

| Client | Proof | Notes |
|--------|-------|-------|
| git | real temp repos (clean rebase, conflict, continue, abort, push `--force-with-lease`, lost lease, cleanup incl. already-gone) | no fake, no mock |
| T3 | stub `t3` executable emitting recorded fixtures from `tests/fixtures/t3/` | fixtures real or derived per RESEARCH table |
| GitHub | stub `gh` executable emitting fixtures from `tests/fixtures/gh/` | body via stdin asserted by stub |
| Telegram | local `http.server` on 127.0.0.1, injectable base URL | token never in `NotifierError` text |
| Redaction (SEC-01) | per client: inject known token, assert absent in exception `str()`, log records, task-store files | |
| Architecture (ARCH-03) | import-linter contract in `make verify` | `clients/*` never import `lifecycle`, `tick`, `operations`, `cli`, each other |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Wave 0 items are built inside the plans that first need them (each lands with its RED tests):

- [ ] `tests/fixtures/t3/` (02-03 T1-T3) and `tests/fixtures/gh/` (02-04 T1-T2) per the RESEARCH fixture table, each dir with a README marking recorded vs derived
- [ ] `tests/fakes.py`: `FakeAgentIDE` ensure part (02-02 T1), full fakes for the three ports (02-06)
- [ ] `tests/redaction.py` `assert_secret_absent` (02-02 T3); `tests/stubs.py` dispatch stub (02-03 T3); `tests/http_stub.py` (02-04 T3)
- [x] Existing `tests/stubs.py`, `tests/factories.py`, `process.py` cover the subprocess boundary (02-01)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Real `t3` thread lifecycle in `factory` container | CLIENT-02 | costs one short agent run; operator only | `make smoke` (opt-in, container) |
| `thread start` on taken branch (server-side failure mode) | P2-D14 | needs a failed agent run | `make smoke`: `test_start_on_taken_branch_fails_inside_t3` (02-07) |
| Real Telegram send + bad-token error text | CLIENT-04 | operator test bot, creds only in operator shell | `make smoke` (`tests/test_smoke_telegram.py`, skipped when env unset) |
| Live `gh` and git push | CLIENT-03 | deferred by operator | tech debt `2026-11-06-gh-telegram-live-smoke-deferred` |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies (02-07 T3 is the manual operator smoke)
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references
- [x] No watch-mode flags
- [ ] Feedback latency < 90s (confirm on first run)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
