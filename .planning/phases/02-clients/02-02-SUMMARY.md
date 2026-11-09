---
phase: 02-clients
plan: 02
subsystem: clients
tags: [ports, t3, init, redaction, import-linter, pydantic]
requires:
  - phase: 02-clients
    provides: process.run, redact, failure_detail, tests/stubs.py, six import contracts (plan 02-01)
provides:
  - init --checkout registering the checkout as a T3 project through the real T3Client
  - core client contract in models.py and ports.py (AgentIDE, CodeHost, Notifier, ProjectRegistry and neutral errors)
  - T3Config(provider, model) and AlertsConfig(destination) config shapes
  - import guards for ports, clients and core; ThreadStatus status-guard exemption (L22 amendment)
  - secret_values plus tests/redaction.assert_secret_absent for every later client plan
affects: [02-03, 02-04, 02-05, 02-06, 02-07]
actuals:
  tokens: 7500
  tasks: 3
  commits: 4
tech-stack:
  added: []
  patterns: [composition seam via injected ProjectRegistry, real stub executables, env allowlist for child processes]
key-files:
  created:
    - src/code_factory/ports.py
    - src/code_factory/clients/t3.py
    - tests/fakes.py
    - tests/redaction.py
    - tests/test_init.py
    - tests/conftest.py
  modified:
    - src/code_factory/models.py
    - src/code_factory/process.py
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/factories.py
    - tests/test_cli.py
    - tests/test_models.py
    - tests/test_process.py
    - tests/test_architecture.py
    - docs/design/v0.md
    - .planning/intel/constraints.md
key-decisions:
  - "P2-D01: init runs t3 project add first and writes factory.yaml only on success; an existing project counts as success"
  - "L22 amendment (operator 2026-11-09): ThreadStatus stays in core models.py; the status guard exempts only its member values"
  - "ruff N818 ignored project-wide: the planned port errors (AgentIDEUnavailable, ThreadNotFound, PrAlreadyExists) have no Error suffix"
requirements-completed: [CLIENT-02, CLIENT-05, ARCH-02, ARCH-03, SEC-01]
status: complete
---

# Phase 2 Plan 02: Core client contract and `init --checkout` tracer Summary

`code-factory init --target <url> --checkout <path>` now registers the checkout as a T3 project through the real `T3Client` (proven against a stub `t3` first on PATH) before writing `factory.yaml`, backed by vendor-neutral core ports and result types, tightened import guards, and secret redaction that the later client plans reuse.

## Commits

- f0f6661 feat(02-02): register the checkout as a T3 project in init (Task 1 tracer)
- 7fe399d feat(02-02): add core client types and ports (Task 2)
- 2e6b082 docs(02-02): drop the T3 project id and document init --checkout (Task 2 docs)
- 80c3e42 feat(02-02): redact container secrets in T3 client errors (Task 3)

## What was built

- Task 1: `ports.py` (ProjectRegistry, AgentIDEError, AgentIDEUnavailable), `clients/t3.py` (`T3Client.ensure_project`, `from_environ`, `_run`, `_failure`), `Operations(store, now, projects)`, `cli.main(argv, *, projects)`, required `--checkout`, client keys appended to `LOG_FIELDS`. 11 tests in `tests/test_init.py` (stub t3, fake seam, relative checkout, already registered, server down, other failure, missing binary, missing flag, project-first ordering, log formatter allowlist). `tests/test_cli.py` and `tests/factories.py` moved to the fake seam.
- Task 2: ThreadStatus, ThreadState, ThreadStart, SendReceipt, PrState, PrRef, AgentChoice, title_branch, ThreadTitleError, ThreadSpec, Clean, Conflict in models.py; AgentIDE, CodeHost, Notifier and the remaining errors in ports.py; `T3Config` lost the project id, `AlertsConfig` is `destination` only; `enum_member_values`, `PORTS_IMPORT_ALLOWLIST` and the two ThreadStatus guard tests; pyproject contracts; design doc sections 9, 10, 13 and intel constraints.
- Task 3: `SECRET_NAME_SUFFIXES` and `secret_values` in process.py, `T3Client.from_environ` passes them as secrets, `tests/redaction.assert_secret_absent` with self-tests, init redaction tests and a stub-recorded child env test (only PATH and HOME).

## Verification

`make verify` after the last commit: `659 passed in 30.54s`, lint, mypy strict, lint-imports (6 kept) and marker scan clean. Every commit also passed the pre-commit hook (`make verify`).

### Contract probe (reverted)

```
operations.py + "import code_factory.clients.t3":
core modules import neither clients nor process (ARCH-03, P2-D17) BROKEN
Contracts: 5 kept, 1 broken.
code_factory.operations is not allowed to import code_factory.clients:
code_factory.operations is not allowed to import code_factory.process:

clients/t3.py + "import code_factory.task_store":
clients import no app layer (ARCH-03) BROKEN
Contracts: 5 kept, 1 broken.
code_factory.clients.t3 is not allowed to import code_factory.task_store:
(also lifecycle, pipeline, reports)

after revert: Contracts: 6 kept, 0 broken.
```

### Status-guard probe (reverted)

`PROBE = "blocked"` appended to models.py: `tests/test_architecture.py -k names_a_status` fails with `assert ["models.py 292: 'blocked'"] == []`. After revert it passes. ThreadStatus member values are exempt, every other status name in models.py still fails.

## Deviations from Plan

### Execution-mode deviations

**1. [Orchestrator override] No separate RED commits.** The plan's red_policy commits failing tests with `--no-verify` in a worktree. This run was a sequential executor on main with "no `--no-verify`" and a pre-commit hook that runs `make verify`, so a tests-only failing commit cannot land. For each task the tests were written first and run to a confirmed failure (ImportError on `code_factory.ports`, `AgentChoice`, `secret_values`), then committed together with the implementation in one passing commit. Task 1's acceptance line "test commit before feat commit in git log" is therefore not met.

### Auto-fixed Issues

**2. [Rule 3 - Blocking] ruff N818 on planned error names.** `AgentIDEUnavailable` (and later `ThreadNotFound`, `PrAlreadyExists`) are named by the plan and lack the `Error` suffix. Added `ignore = ["N818"]` to `[tool.ruff.lint]`. Commit f0f6661.

**3. [Rule 3 - Blocking] ruff TRY003 on `raise self._failure(...)`.** Assigned the error to a local and raised it. Commit f0f6661.

**4. [Rule 1 - Bug] Stale CLI log handler broke unrelated tests.** `Operations.init` now logs, and `factories.init_store` calls it directly. `cli.main` leaves a handler on the `code_factory` logger bound to an earlier test's closed capture stream, so a later test printed `--- Logging error ---` to stderr (2 failures in `test_show_and_tick.py`). Added autouse fixture in new `tests/conftest.py` that clears the package logger handlers after each test. Commit f0f6661.

**5. [Plan wording] stderr "starts with" check.** The plan asks for stderr to start with `code-factory: project add failed:`. stderr also carries JSON log lines emitted before the error, so tests assert on the single `code-factory:` line instead (`error_lines` helper in `tests/test_init.py`). Behavior is unchanged.

**6. [Typing] `ThreadState(**dict)` rejected by mypy strict.** Tests build it with `model_validate` instead. Commit 7fe399d.

## Known Stubs

None. `FakeAgentIDE` only implements `ensure_project`; plan 02-06 completes it as planned.

## Threat Flags

None beyond the plan's threat model. T-02-10 through T-02-16 mitigations are test-covered: redaction (init error and success paths, log records, store files), child env allowlist, formatter allowlist, project-first ordering, `destination`-only alerts config, timeout mapped to `AgentIDEUnavailable`.

## Debt / ideas filed

None filed. Note for later plans: `cli.configure_logging` replaces handlers bound to the current `sys.stderr`; tests now clear them via `tests/conftest.py`.

## Self-Check: PASSED

Files exist: ports.py, clients/t3.py, tests/fakes.py, tests/redaction.py, tests/test_init.py, tests/conftest.py. Commits f0f6661, 7fe399d, 2e6b082, 80c3e42 exist. Acceptance greps checked: no `monkeypatch.setattr` in test_init.py, no `code_factory.clients` in operations.py, no `project_id`/`telegram_chat_id` in models/docs/intel, no `t3|github|telegram` in ports.py, `ThreadStatus(StrEnum)` in models.py, `init --target <repo_url> --checkout <path>` in both docs.
