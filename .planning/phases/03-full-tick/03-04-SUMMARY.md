---
phase: 03-full-tick
plan: 04
subsystem: stages
tags: [command-stage, detached-process, posix-spawn, process-group, verify-log, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "StageExecutor protocol, StageContext, Started/Running/Finished/RunError, StageSetupError, RunFacts (plan 03-01)"
provides:
  - "process.spawn_detached and process.kill_group"
  - "stages/command.CommandExecutor: detached, file-based, re-attachable command stage with one built-in retry"
  - "run-dir files per command run: command.started, pid, verify.log, exit_code"
affects: [03-09]
actuals:
  tokens: 6300
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns:
    - "detached run state lives only in the run dir; start re-attaches when any marker file exists, poll reads files"
    - "operator command reaches sh as a positional parameter of a fixed wrapper script, never spliced into it"
    - "tail is redacted before it is clipped so a secret cannot straddle the clip edge"
key-files:
  created:
    - src/code_factory/stages/command.py
    - tests/test_stage_command.py
    - docs/tech_debt/active/2026-11-09-detached-spawn-has-no-new-session.md
  modified:
    - src/code_factory/process.py
    - src/code_factory/cli.py
    - tests/test_process.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "spawn_detached uses posix_spawnp setpgroup=0, not setsid=True: this interpreter's posix_spawn raises NotImplementedError for setsid; the child leads its own process group, which is what kill_group needs"
  - "A failed spawn removes command.started and re-raises ProcessStartError, so the next tick starts again instead of re-attaching to a run that never launched"
  - "Tail is redacted over the whole log, then clipped to the last 4000 characters"
requirements-completed: [STAGE-03, TICK-07]
coverage:
  - id: D1
    description: "command stage starts detached and returns at once; output only to verify.log; exit status via atomic exit_code"
    requirement: STAGE-03
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_a_passing_command_finishes_with_ok_evidence"
        status: pass
      - kind: unit
        ref: "tests/test_process.py::test_spawn_puts_the_child_in_its_own_process_group"
        status: pass
    human_judgment: false
  - id: D2
    description: "start re-attaches to a run dir holding any marker and launches nothing"
    requirement: STAGE-03
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_start_twice_spawns_once"
        status: pass
      - kind: integration
        ref: "tests/test_stage_command.py::test_start_with_only_an_exit_file_launches_nothing_and_poll_finishes"
        status: pass
    human_judgment: false
  - id: D3
    description: "failing command runs a second time; exit_code is the second run's; log holds both split by the retry marker"
    requirement: STAGE-03
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_a_failing_command_runs_twice_and_reports_the_second_exit_code"
        status: pass
      - kind: integration
        ref: "tests/test_stage_command.py::test_a_flaky_command_passes_on_the_built_in_retry"
        status: pass
    human_judgment: false
  - id: D4
    description: "tail is runner-produced evidence, last 4000 chars, container secrets redacted; child env holds only PATH, HOME, LANG"
    requirement: STAGE-03
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_container_secret_values_are_redacted_from_the_tail"
        status: pass
      - kind: integration
        ref: "tests/test_stage_command.py::test_the_child_env_holds_only_path_home_and_lang"
        status: pass
      - kind: integration
        ref: "tests/test_stage_command.py::test_the_tail_keeps_only_the_last_4000_characters"
        status: pass
    human_judgment: false
  - id: D5
    description: "cancel SIGTERMs the whole process group named by the pid file; quiet when no pid"
    requirement: TICK-07
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_cancel_kills_the_whole_process_group"
        status: pass
      - kind: unit
        ref: "tests/test_process.py::test_kill_group_stops_the_child_and_its_forked_helper"
        status: pass
      - kind: unit
        ref: "tests/test_stage_command.py::test_cancel_without_a_pid_file_logs_and_does_nothing"
        status: pass
    human_judgment: false
  - id: D6
    description: "command string passed as a positional parameter; quotes and $ run unchanged in the worktree; poll heartbeat is the log mtime"
    requirement: STAGE-03
    verification:
      - kind: integration
        ref: "tests/test_stage_command.py::test_the_command_reaches_sh_unchanged_and_runs_in_the_worktree"
        status: pass
      - kind: integration
        ref: "tests/test_stage_command.py::test_poll_before_the_exit_reports_running_with_the_log_mtime"
        status: pass
    human_judgment: false
duration: 14min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 04: Command Stage Executor Summary

**A `command` stage now runs detached in its own process group through a fixed `sh` wrapper (output to `verify.log`, atomic `exit_code`, one built-in retry), re-attaches to its run dir after a crash, and reports a secret-redacted 4000-character tail as runner-produced evidence.**

## Performance

- **Duration:** about 14 min
- **Completed:** 2026-11-09
- **Tasks:** 2
- **Files:** 5 modified or created in src and tests, plus one debt item and its index row

## Accomplishments

- `process.spawn_detached(argv, env=...)` starts a child with stdio on `/dev/null`, exactly the given env, in its own process group, and returns the pid without leaving a Popen object behind (no ResourceWarning under `filterwarnings = error`). `process.kill_group(pid)` returns False when the group is already gone.
- `CommandExecutor` (`stages/command.py`): `start` writes `command.started`, spawns, writes `pid`; `poll` returns `Running` (heartbeat = log mtime, or the lease send time before the log exists) until `exit_code` exists, then `Finished(VerifyLog)`; `cancel` signals the group from the pid file.
- Wrapper script takes the command, log, exit file and cwd as `$1..$4`; a failed `cd` yields exit code 127; a failing command runs once more and the log keeps both outputs split by `--- retry ---`.
- `pid` added to the `LOG_FIELDS` allowlist so the spawn and start log lines are not silently stripped.

## Task Commits

1. **Task 1: detached spawn and process-group kill** - `a3e44f9` (feat)
2. **Task 2: file-based command executor with one retry** - `5aa0ffc` (feat)

## Verification

`make verify` (run after each task): ruff, mypy strict, import-linter (9 kept, 0 broken), marker scan clean, `1189 passed, 4 deselected in 38.18s`. `tests/test_stage_command.py`: 21 tests, under 1 s. `tests/test_process.py -k "spawn or kill_group"`: 8 new process tests.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `setsid=True` unavailable; used `setpgroup=0`**
- **Found during:** Task 1 (GREEN)
- **Issue:** `os.posix_spawnp(..., setsid=True)` raises `NotImplementedError: setsid unavailable on this platform` on this interpreter (Python 3.14.7, standalone build).
- **Fix:** `setpgroup=0` makes the child its own process-group leader (`pgid == pid`), which is all `kill_group` and Ctrl-C isolation need. The test asserts `getpgid(pid) == pid` and differs from the parent's group instead of `getsid`.
- **Impact:** acceptance line `grep -n "setsid=True" src/code_factory/process.py` prints 0 lines, not 1. Filed `docs/tech_debt/active/2026-11-09-detached-spawn-has-no-new-session.md` (nice, trigger: interpreter gains setsid or a hangup kills a verify run).
- **Files modified:** src/code_factory/process.py, tests/test_process.py
- **Commit:** a3e44f9

**2. [Rule 3 - Blocking] RED commits not made separately**
- **Issue:** the plan's red policy asks for `--no-verify` RED commits; the orchestrator forbids `--no-verify` and the pre-commit hook runs `make verify`.
- **Fix:** wrote the tests first and watched them fail (ImportError on `kill_group`, then on `code_factory.stages.command`), then committed tests and implementation together, one `feat` commit per task. Same handling as 03-01.

**3. [Rule 2 - Missing critical] Spawn failure rolls back `command.started`**
- **Issue:** if `spawn` raised after `command.started` was written, the next tick would re-attach to a run that never launched and wait for the stage timeout.
- **Fix:** `start` removes the marker and re-raises `ProcessStartError`; covered by `test_a_failed_spawn_rolls_back_the_started_marker`. Tick handling of `ProcessStartError` from `start` is plan 03-09.

**4. [Rule 3 - Blocking] `LOG_FIELDS` gained `pid`**
- `src/code_factory/cli.py` is not in the plan's file list; without the key the JSON formatter drops `pid` from the `process spawned`, `process group signalled` and `command started` lines.

## Debt

- Filed `2026-11-09-detached-spawn-has-no-new-session` (nice), INDEX row added.
- `2026-11-09-process-timeout-kills-only-child` stays active: the blocking `process.run` is untouched (plan: leave it); only the detached path got group kill.

## Known Stubs

None.

## TDD Gate Compliance

RED was observed (collection ImportError before each implementation) but not committed separately: the orchestrator forbids `--no-verify` and the hook runs `make verify`. Git history has two `feat(03-04)` commits and no `test(03-04)` commit. WARNING per gate rules: RED gate commit missing.

## Threat Flags

None beyond the plan's register. T-03-04-01 (tail redaction, no token in child env) and T-03-04-02 (command as `$1`) are covered by tests; T-03-04-04 (hung verify) by `cancel` plus detached start, with the stage-timeout caller in 03-09.

## Self-Check: PASSED

- Files: src/code_factory/stages/command.py, tests/test_stage_command.py, docs/tech_debt/active/2026-11-09-detached-spawn-has-no-new-session.md found.
- Commits: a3e44f9, 5aa0ffc found in git log.
