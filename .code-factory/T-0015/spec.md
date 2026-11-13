# T-0015 spec: command cancel never signals a finished or reused pid

## Goal
`CommandExecutor.cancel` (`src/code_factory/stages/command.py`) today reads `pid` and calls
`kill_group(pid)` → `os.killpg(pid, SIGTERM)` with no checks. Tick calls it on budget
exhaustion and on stall (`tick.py` ~596, ~868). Fix three holes:

1. Run already finished (`exit_code` exists) → still signals whatever now owns that pgid.
2. Pid reused by an unrelated process (e.g. `t3 serve` after days of uptime) → killed.
3. `start()` writes `command.started`, spawns, *then* writes `pid`; a crash between spawn and
   that write leaves an orphan wrapper nobody can cancel.

## Changes
1. **Wrapper writes its own pid file.** `WRAPPER_SCRIPT`'s first action (before `: > "$2"`)
   writes `"<pid> <start_ticks>\n"` to a temp file and `mv`s it onto the pid file, where
   `<pid>` is `$$` and `<start_ticks>` is field 22 (starttime) of `/proc/$$/stat`. The pid file
   path is passed as a new positional argument (`$5`). Reference one-liner that works with the
   current wrapper (comm is `sh`, no spaces):
   `echo "$$ $(cut -d ' ' -f 22 /proc/$$/stat)" > "$5.tmp"` then `mv "$5.tmp" "$5"`.
   `start()` no longer writes `PID_FILE`; it still writes `command.started` before spawning,
   still logs `command started` with the pid returned by `spawn`, and keeps the re-attach
   check on `STARTED_FILE`/`PID_FILE`/`EXIT_FILE` unchanged.
2. **Pid file format** becomes exactly two whitespace-separated integers: `<pid> <start_ticks>`.
   `_read_pid` returns `(pid, start_ticks)` or `None` when the file is missing, unreadable, or
   not exactly two ints (an old one-int file counts as `None`).
3. **New I/O boundary** in `src/code_factory/process.py`:
   `process_start_ticks(pid: int) -> int | None` — reads `/proc/<pid>/stat`, parses after the
   last `)` (comm may contain spaces/parens), returns field 22 as int; `None` if the file
   cannot be read (process gone).
4. **`cancel` decides in this order, each skip with a log line and no signal:**
   - `exit_code` file exists → info `command already finished`, return.
   - `_read_pid` is `None` → warning `no pid to signal` (existing message), return.
   - `start_ticks(pid) != recorded` (includes `None` = gone) → warning
     `pid is no longer the command` with `pid` in `extra`, return.
   - otherwise `self.kill(pid)`.
   `CommandExecutor.__init__` gets an injectable `start_ticks: Callable[[int], int | None] =
   process_start_ticks` alongside `spawn` / `kill` so tests can fake it.
5. **Tests.**
   - `tests/test_stage_command.py`: update `test_a_passing_command_finishes_with_ok_evidence`
     and `test_cancel_kills_the_whole_process_group` for the two-int format; add unit tests for
     each skip branch (finished, legacy/garbled pid file, mismatched start ticks, process gone)
     asserting the fake `kill` is not called and the log message; add a test that the pid file
     is written even when `spawn` raises after spawning (crash window).
   - `tests/test_process.py`: `process_start_ticks` returns the real value for a live child
     and `None` for a pid with no `/proc` entry.
   - `tests/tick_harness.py`: the fake `spawn` must write `"<PID> <ticks>\n"` to the pid-file
     argument of the wrapper argv (since the real wrapper no longer runs and `start()` no longer
     writes it), and the executor gets a fake `start_ticks` returning that same `ticks`, so
     `test_a_running_task_whose_in_flight_cost_reaches_the_budget_is_cancelled_and_fails` keeps
     asserting `killed == [PID]`.
6. **Tech debt bookkeeping** (same commit as the fix): flip
   `docs/tech_debt/active/2026-11-10-command-cancel-signals-reused-pid.md` to
   `Status: resolved` + `Resolved in: <sha>`, `git mv` into `docs/tech_debt/resolved/`, move the
   INDEX row from Active to Resolved.

## Non-goals
- Killing stray background children left in the group after the wrapper itself exited.
- Session isolation (`setsid`) — separate item `2026-11-09-detached-spawn-has-no-new-session.md`.
- Fsync for the wrapper's shell-side writes (pid / exit_code); T-0014 covers Python-side writes only.
- Escalating SIGTERM to SIGKILL, or waiting for the group to die.
- Changing how tick reacts after `cancel` (failure / budget paths stay as they are).
- Cancelling a run started by the old code (one-int pid file): it is deliberately skipped with
  a warning; the runner is pinned per image (L28), so only runs in flight across an upgrade hit it.

## Acceptance checks
Run from the repo root of the implemented branch. `scenario.py` is at
`.code-factory/T-0015/scenario.py`
and drives the real `CommandExecutor` with real processes (it imports helpers from
`tests/test_stage_command.py`: `BASE_ENVIRON`, `ctx_of`, `is_alive`, `setup_dirs`,
`wait_until` — keep those names).

1. `uv run python .code-factory/T-0015/scenario.py 2>/dev/null`
   -> expected: exactly these six lines, in order:
   ```
   pid_file_format ok
   matching_start_killed True
   reused_pid_spared True
   legacy_pid_file_spared True
   finished_run_not_signalled True
   crash_after_spawn_cancellable True
   ```
   (on the current main code it crashes with `AssertionError: no pid file`).
2. `grep -c "def process_start_ticks" src/code_factory/process.py` -> expected: `1`.
3. `grep -n "PID_FILE" src/code_factory/stages/command.py | grep -c "write_file_atomic\|write_text_atomic"` -> expected: `0` (Python no longer writes the pid file).
4. `uv run pytest tests/test_stage_command.py tests/test_process.py tests/test_tick_budget.py tests/test_tick_guards.py -q 2>&1 | tail -1` -> expected: a line containing `passed` and neither `failed` nor `error`.
5. `ls docs/tech_debt/resolved/2026-11-10-command-cancel-signals-reused-pid.md && grep -c "Status: resolved" docs/tech_debt/resolved/2026-11-10-command-cancel-signals-reused-pid.md; ls docs/tech_debt/active/2026-11-10-command-cancel-signals-reused-pid.md` -> expected: the resolved path, then `1`, then `ls` error `No such file or directory` for the active path.
6. `bash -o pipefail -c 'make verify 2>&1 | tail -3'; echo "exit=$?"` -> expected: pytest summary with `passed`, no `failed`, then `exit=0`.

## Open questions
None. Recorded choice: an old-format pid file is treated as unverifiable and not signalled
(stability over reach).
