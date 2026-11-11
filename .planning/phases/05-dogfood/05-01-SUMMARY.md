---
phase: 05-dogfood
plan: 01
subsystem: infra
tags: [pinned-runner, git-archive, export-subst, docker, journal]
requires:
  - phase: 04-watchdog-alerts-and-debt-feeder
    provides: daemon, factory image, decision log through L27
provides:
  - runner_sha on every tick journal line (export-subst runner_sha.txt)
  - make factory.build REF=<commit>: image runner installed from one commit's archive
  - operator guide for moving and rolling back the pin
  - L28 opened (Pinned runner group)
affects: [05-02, 05-03, 05-04, 05-05, 05-06]
tech-stack:
  added: []
  patterns: [export-subst sha embedding, uv tool install --constraints from archived uv.lock]
key-files:
  created:
    - .gitattributes
    - src/code_factory/runner_sha.txt
    - src/code_factory/build_info.py
    - tests/test_build_info.py
    - tests/test_infra_runner_pin.py
    - docs/tech_debt/active/2026-11-11-smoke-replaces-pinned-runner.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/tick.py
    - src/code_factory/cli.py
    - tests/test_models.py
    - tests/test_architecture.py
    - tests/tick_harness.py
    - infra/factory/Dockerfile
    - infra/factory/compose.yaml
    - Makefile
    - .gitignore
    - docs/guides/factory-container.md
    - docs/design/v0.md
    - docs/architecture/decision_log.md
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Runner sha embedded by export-subst in runner_sha.txt, not ENV from the build arg"
  - "No guarded factory.update target; update and rollback documented in the guide (D-02)"
requirements-completed: [DOG-01]
status: complete
completed: 2026-11-11
actuals:
  tokens: 30000
  tasks: 3
  commits: 2
---

# Phase 5 Plan 1: Pinned runner Summary

Image runner is the `git archive` of one commit (`make factory.build REF=<sha>`), and every tick journal line records that sha as `runner_sha`.

## Phase 4 re-check

Task 1, read-only, all verify commands passed. Outputs:

- main is an ancestor of HEAD
- `models.py:217` `DebtPreference`, `:219` `EFFORT`
- `models.py:159` `source: str | None`
- `docs/tech_debt/TEMPLATE.md:4` `Effort:`
- `cli.py:179` daemon subcommand, `:592` handler; `infra/factory/start-daemon.sh` exists; `entrypoint.sh:34` `factory-daemon &`
- `task_store.py:37` `DAY_SPEND_FILE`
- decision log: L26 at line 993, L27 at 1157, L28 absent

## Tasks

1. Re-check Phase 4 shapes: no commit (read-only).
2. Tracer: sha reaches every tick journal line: `4110676`.
3. Image runner layer, `make factory.build REF=`, guide, L28, debt: `76499b7`.

## Planner choices

- Sha embedded by `export-subst` (`.gitattributes` on `src/code_factory/runner_sha.txt`). A working-tree run keeps the unexpanded placeholder and records `None`. Rejected: `ENV` from the build arg.
- `runner_sha` is written by `Tick._commit` on every line it commits; operator command lines leave it `None`.
- Update/rollback documented only (D-02); no `factory.update` target.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Extra file outside the plan list**
- **Found during:** Task 2
- **Issue:** the tick test rig needed to inject a runner sha.
- **Fix:** `Rig.runner_sha` in `tests/tick_harness.py`.
- **Commit:** `4110676`

Otherwise none; the plan ran as written. The Task 3 test draft from the scratchpad was used as `tests/test_infra_runner_pin.py` after a red run (7 failed, 1 passed).

## Verification

- `uv run pytest tests/test_infra_runner_pin.py -q`: `8 passed in 0.27s`
- `make verify`: `1942 passed, 6 deselected in 136.98s (0:02:16)`, exit 0 (lint, format, mypy, import-linter, marker scan all clean). The pre-commit hook re-ran it on the Task 3 commit and passed.
- Acceptance greps: one `ARG CODE_FACTORY_REF`, one `uv tool install --constraints`, `factory-daemon &` still in `entrypoint.sh`, `factory.update:` absent.

## Unverified (needs Docker, run in plan 05-06 Task 3 by the operator)

The real image build was not run. The Dockerfile `RUN` logic was simulated outside Docker on a `git archive` of HEAD: `runner_sha.txt` expanded to the commit sha, `uv export --frozen --no-dev --no-emit-project --no-hashes` exited 0, `uv build --wheel` succeeded, and the wheel's `code_factory/runner_sha.txt` matched the sha. Not exercised: `uv tool install` into the factory user's tool dir, `code-factory --help` in the image, and the label.

## Known Stubs

None.

## Notes

- Debt filed: `docs/tech_debt/active/2026-11-11-smoke-replaces-pinned-runner.md` (must, high), INDEX row added.
- The first bullet of active debt `2026-11-11-factory-image-lacks-code-factory-and-daemon-logs` (no code-factory in the image) is addressed by this plan once the image is built; the file was left open for the daemon-log and empty-prices bullets.

## Self-Check: PASSED

Commits `4110676` and `76499b7` exist; all created files present.
