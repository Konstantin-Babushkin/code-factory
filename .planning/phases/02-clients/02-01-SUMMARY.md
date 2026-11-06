---
phase: 02-clients
plan: 01
subsystem: infra
tags: [subprocess, redaction, import-linter, pytest-markers]
requires:
  - phase: 01-store-and-lifecycle
    provides: pure core, import-linter setup, test helper style
provides:
  - process.run with explicit env, cwd, mandatory timeout and one safe log line per call
  - redact and failure_detail (redact before clip)
  - tests/stubs.py stub executables for client tests
  - six import-linter contracts (ARCH-03 added, ARCH-02 re-scoped)
  - smoke marker and make smoke
affects: [02-02, 02-03, 02-04, 02-05]
actuals:
  tokens: 3560
  tasks: 2
  commits: 3
tech-stack:
  added: []
  patterns: [real stub executables instead of subprocess monkeypatching, program-basename-only logging]
key-files:
  created:
    - src/code_factory/process.py
    - src/code_factory/clients/__init__.py
    - tests/stubs.py
    - tests/test_process.py
  modified:
    - pyproject.toml
    - Makefile
key-decisions:
  - "P2-D04, P2-D05, P2-D08, P2-D10 implemented as planned"
requirements-completed: [CLIENT-05, SEC-01, ARCH-03]
status: complete
---

# Phase 2 Plan 01: Process runner, redaction, import contracts, smoke target Summary

`process.run` runs argv with a replaced (never merged) env, mandatory timeout and closed stdin, logs only program basename, exit code and duration, and ships with redact-before-clip helpers, real stub executables for tests, six import contracts and an opt-in `smoke` marker.

## Commits

- 037bf05 test(02-01): add failing process runner and redaction tests (RED, `--no-verify`, worktree only)
- c1ae5d5 feat(02-01): add process runner and secret redaction (GREEN)
- 93e3b71 build(02-01): add ARCH-03 import contracts and smoke marker

## Task 1 notes

16 tests in tests/test_process.py (the plan asked for at least 15), all against real stub executables; no subprocess monkeypatching. Timeout test uses `exec sleep 30` so the kill hits the real process. Log test asserts no `SECRET` substring anywhere in `vars(record)`.

## Task 2 evidence

`uv run lint-imports` after the change: `Contracts: 6 kept, 0 broken.`

Probe (a): clients/probe_a.py imports lifecycle, probe_b.py imports probe_a:

```
clients are independent of each other (ARCH-03) BROKEN
clients import no app layer (ARCH-03) BROKEN
Contracts: 4 kept, 2 broken.
code_factory.clients.probe_b is not allowed to import code_factory.clients.probe_a
code_factory.clients.probe_a is not allowed to import code_factory.lifecycle
```

Probe (b): `import code_factory.process` added to models.py:

```
pure core and store make no subprocess or network calls (ARCH-02) BROKEN
models and lifecycle import neither clients nor process (ARCH-03) BROKEN
Contracts: 4 kept, 2 broken.
code_factory.models is not allowed to import code_factory.process:
-   code_factory.models -> code_factory.process (l.1)
```

(ARCH-02 also breaks transitively: process imports subprocess.)

Probe (c): `import subprocess` added to task_store.py:

```
pure core and store make no subprocess or network calls (ARCH-02) BROKEN
Contracts: 5 kept, 1 broken.
code_factory.task_store is not allowed to import subprocess:
-   code_factory.task_store -> subprocess (l.1)
```

All probes removed; models.py, task_store.py unmodified.

Marker probe (temporary tests/test_probe_smoke.py, deleted):

- `uv run pytest -q tests/test_probe_smoke.py` -> `1 passed, 1 deselected`
- `uv run pytest -q -m smoke tests/test_probe_smoke.py` -> ran only the marked test; output shows `1 passed, 1 deselected`
- `uv run pytest --markers` lists `@pytest.mark.smoke: operator-run, needs the factory container, costs an agent run`, no warning
- `make -n smoke` -> `uv run pytest -m smoke`; `make -n verify | grep -c smoke` -> 0

## Deviations from Plan

None - plan executed as written. Minor notes:

- lint-imports must run from the repo root (run from `src/code_factory` it prints "Could not read any configuration"); the first probe attempt ran from the wrong directory and was redone.
- A `# noqa: S603` on the subprocess call was flagged by RUF100 (S rules not enabled) and removed.
- `make smoke` was not run (no smoke test exists yet; pytest would exit 5; 02-03 ships the first).

## Known Stubs

None.

## Threat Flags

None. process.py is the planned trust boundary; T-02-01, -02, -05, -06, -09 mitigations are test-covered.

## Debt / ideas filed

None.

## Self-Check: PASSED

Files exist (process.py, clients/__init__.py, stubs.py, test_process.py); commits 037bf05, c1ae5d5, 93e3b71 exist; uv.lock unchanged.
