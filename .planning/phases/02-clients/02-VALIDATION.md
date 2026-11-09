---
phase: 02
slug: clients
status: draft
nyquist_compliant: false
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

Filled by the planner: one row per task with its automated command (see PLAN.md `<verify>` blocks). Boundary proof types per client:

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

- [ ] `tests/fixtures/t3/` and `tests/fixtures/gh/` recorded per RESEARCH fixture table
- [ ] `tests/fakes.py` — scriptable in-memory fakes for the three ports
- [ ] Existing `tests/stubs.py`, `tests/factories.py`, `process.py` cover subprocess boundary

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Real `t3` thread lifecycle in `factory` container | CLIENT-02 | costs one short agent run; operator only | `make smoke` (opt-in, container) |
| `thread start` on taken branch (server-side failure mode) | P2-D14 | needs a paid agent run | operator probe command in `02-RESEARCH.md` § Open/Unverified |
| Live `gh` and Telegram | CLIENT-03/04 | deferred by operator | tech debt `2026-11-06-gh-telegram-live-smoke-deferred` |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 90s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
