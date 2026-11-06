---
phase: 01-store-and-lifecycle
plan: 04
subsystem: operations
tags: [cli, operator-commands, json-logs, dry-run, decision-log]
requires: [01-02, 01-03]
provides:
  - Operations.approve, reject, hold, resume, cancel, show, status(task_id), plan_tick
  - StateChange, TaskDetails, TickPlan
  - JsonLogFormatter and per-call logger setup in cli.main
  - CLI subcommands approve, reject --notes [--respec], hold, resume, cancel, show, status <id>, tick --dry-run
  - decision log entry L16 (D-01..D-08), overview.md main pieces, v0.md section 10 reject delta
affects: [Phase 2 tick dispatch, future Telegram bot]
status: complete
actuals:
  tokens: 9190
  tasks: 3
  commits: 5
key-files:
  created:
    - tests/test_operator_commands.py
    - tests/test_show_and_tick.py
  modified:
    - src/code_factory/operations.py
    - src/code_factory/cli.py
    - tests/factories.py
    - docs/design/v0.md
    - docs/architecture/overview.md
    - docs/architecture/decision_log.md
key-decisions:
  - "L16 logs D-01..D-08; retry -> queued stays out of the log (Phase 3 open item)"
requirements-completed: [OPS-03, OPS-04, OPS-05, OPS-06, OPS-07, OPS-08, OPS-09, OPS-10, OBS-01]
---

# Phase 1 Plan 04: Operator commands Summary

Operator can approve, reject (with notes, optional respec), hold, resume, cancel, show and preview `tick --dry-run`, all through cli -> operations -> lifecycle.transition -> save_transition under the tick lock, with allowlisted JSON logs on stderr.

## Commits

| Commit | Subject |
|--------|---------|
| 725248f | test(01-04): add failing operator steering command tests (RED, --no-verify) |
| 552c124 | feat(01-04): add approve, reject, hold, resume and cancel commands |
| 562346e | test(01-04): add failing show, status-by-id and tick dry-run tests (RED, --no-verify) |
| ce82aae | feat(01-04): add show, status by id and tick dry-run |
| 2887a38 | docs(01-04): record M1 module map and gap resolutions (L16) |

## Accomplishments

- One `_steer` helper: load config, take lock, load task, compute transition (illegal -> log "transition refused" + raise before any write), append reject notes, then save_transition. Refused commands leave the store byte-identical (6 parametrized cases incl. lock held, path-like id, empty notes).
- JsonLogFormatter emits only at/level/logger/event plus allowlisted fields (task_id, from_state, to_state, reason, decision, stage, attempt); every log line carries attempt; tests assert brief and notes text never reach stderr.
- `tick --dry-run` (required flag, plain `tick` is argparse exit 2) takes the lock, logs one line per decision, writes nothing; lock held prints "tick skipped: lock held", exit 0.
- Manual round trip in a tmp store (init, add, tick --dry-run, hold, double hold refused, resume, approve-on-queued refused, reject without notes exit 2, `show ../x` exit 1, status id --json, show, cancel, double cancel refused) behaved as specified.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] RED test assumed feature/debt lines come first**
- **Found during:** Task 2 GREEN
- **Issue:** decide_dispatches sorts all feature candidates (incl. the approved T-0003) before debt, so the debt line was third, not second.
- **Fix:** test asserts feature line index < debt line index instead of fixed positions.
- **Files modified:** tests/test_show_and_tick.py (in the GREEN commit)

**2. [Rule 3 - Blocking] Lint: TRY003 on inline exception message**
- **Fix:** added `EmptyNotesError(InvalidInputError)` in operations.py, same pattern as InvalidTitleError.

### Notes

- tests/factories.py also gained `init_store` and `run_cli` helpers (shared by both new test modules); `tests/test_cli.py` keeps its own copy of `run_cli`, untouched.
- `test_tick_without_dry_run_is_usage_error` and `test_reject_without_notes_is_usage_error` passed already in RED (argparse rejects unknown command / missing arg); they remain as regression tests.
- task_store.py, lifecycle.py, models.py were not modified.
- Worktree branch is `agent/m1-ops` (slash form); not matched by the executor `agent-*` regex, operator named it explicitly. STATE.md, ROADMAP.md, REQUIREMENTS.md untouched per orchestrator instruction.

## Known Stubs

None.

## Threat Flags

None. T-01-03, 04, 06, 10, 12, 14 mitigated and covered by tests.

## Debt filed

None. Existing items (task-store crash windows, run-failed redispatch gap) not touched.

## Self-Check: PASSED
