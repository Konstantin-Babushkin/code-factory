# T-0015 plan: verified command cancel

Spec: `.code-factory/T-0015/spec.md`. A scratch prototype of steps 1-3 made
`.code-factory/T-0015/scenario.py` print all six `ok/True` lines; the same prototype broke three
existing tests, which steps 4-5 cover.

## Step 1: `process_start_ticks` I/O boundary
File: `src/code_factory/process.py`.
- Add, next to `kill_group`:
  ```python
  START_TICKS_FIELD = 19  # field 22 of /proc/<pid>/stat, counted after "pid (comm)"


  def process_start_ticks(pid: int) -> int | None:
      try:
          stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
      except OSError:
          return None
      return int(stat.rsplit(")", 1)[1].split()[START_TICKS_FIELD])
  ```
  Split after the last `)` because comm can hold spaces and parens.
- Tests in `tests/test_process.py`:
  - `test_process_start_ticks_matches_proc_for_a_live_child`: `spawn_detached(("sleep","5"))`,
    compare with a value parsed independently from `/proc/<pid>/stat` (or check
    `isinstance(int)` and `> 0` and that it stays the same on a second call), then `kill_group`.
  - `test_process_start_ticks_is_none_for_a_missing_pid`: use a pid that has no `/proc` entry
    (spawn `true`, wait for it, reap it with `os.waitpid`, then call) → `None`.
Check: `grep -c "def process_start_ticks" src/code_factory/process.py` → `1`;
`uv run pytest tests/test_process.py -q` passes.

## Step 2: wrapper writes the pid file
File: `src/code_factory/stages/command.py`.
- Prepend to `WRAPPER_SCRIPT` (before `: > "$2"`):
  ```sh
  echo "$$ $(cut -d ' ' -f 22 /proc/$$/stat)" > "$5.tmp"
  mv "$5.tmp" "$5"
  ```
- `_wrapper_argv`: append `str(ctx.run_dir / PID_FILE)` after `str(worktree)` (it becomes `$5`).
- `start()`: delete the `write_file_atomic(ctx.run_dir / PID_FILE, ...)` line. Keep the
  `STARTED_FILE` write, the `ProcessStartError` rollback, the re-attach check and the
  `command started` log with `pid`.
Check: `grep -n "PID_FILE" src/code_factory/stages/command.py | grep -c "write_file_atomic\|write_text_atomic"` → `0`.

## Step 3: `cancel` decides before it signals
File: `src/code_factory/stages/command.py`.
- `CommandExecutor.__init__`: new keyword `start_ticks: StartTicks = process_start_ticks`,
  with `type StartTicks = Callable[[int], int | None]` next to `Spawn` / `Kill`; import
  `process_start_ticks` from `code_factory.process`.
- `_read_pid` → returns `tuple[int, int] | None`: missing file, undecodable text, not exactly two
  fields, or non-int fields → `None`.
- Split decide from act: a pure helper `_cancel_skip_reason(...) -> str | None` is optional; the
  simplest acceptable shape is `cancel` itself in this order:
  1. `(run_dir / EXIT_FILE).exists()` → `logger.info("command already finished", extra=...)`, return.
  2. `_read_pid(...) is None` → `logger.warning("no pid to signal", ...)` (unchanged), return.
  3. `self.start_ticks(pid) != recorded_ticks` → `logger.warning("pid is no longer the command",
     extra={**_log_extra(ctx), "pid": pid})`, return.
  4. `self.kill(pid)`.
Check: `uv run python .code-factory/T-0015/scenario.py 2>/dev/null` prints the six lines
`pid_file_format ok`, `matching_start_killed True`, `reused_pid_spared True`,
`legacy_pid_file_spared True`, `finished_run_not_signalled True`,
`crash_after_spawn_cancellable True`.

## Step 4: unit tests in `tests/test_stage_command.py`
Keep the helper names `BASE_ENVIRON`, `ctx_of`, `is_alive`, `setup_dirs`, `wait_until`
(scenario.py imports them).
- `test_a_passing_command_finishes_with_ok_evidence`: pid file now matches `^\d+ \d+$`
  (two ints).
- `test_cancel_kills_the_whole_process_group`: read the wrapper pid as the first field
  (`.split()[0]`).
- New, each with a recording fake `kill` and a fake `start_ticks`, asserting `killed == []`
  and the logger message:
  - finished run: `exit_code` + a valid pid file → `command already finished`.
  - legacy one-int pid file → `no pid to signal`.
  - garbled pid file (`"abc def"`) → `no pid to signal`.
  - mismatched ticks (fake returns recorded+1) → `pid is no longer the command`.
  - process gone (fake returns `None`) → `pid is no longer the command`.
  - matching ticks → `killed == [pid]`.
- New real-process test: `spawn` that calls `spawn_with_env` then raises → after
  `pytest.raises`, `wait_until` the pid file holds two ints, then `cancel` and assert the
  wrapper dies (crash window closed).

## Step 5: tick harness and the tick tests that read the old pid file
- `tests/tick_harness.py`:
  - add `TICKS = 777` beside `PID`.
  - `ProcessLog.spawn` writes `f"{PID} {TICKS}\n"` to `Path(argv[-1])` (the pid-file argument)
    before returning `PID`, standing in for the wrapper.
  - `ProcessLog.start_ticks(self, pid: int) -> int | None`: returns `TICKS`.
  - `make_tick`: pass `start_ticks=self.processes.start_ticks` to `CommandExecutor`.
- `tests/test_tick_dispatch.py::test_command_stage_is_started_in_the_task_worktree_and_the_lease_is_saved`:
  worktree is now `argv[-2]` (the pid path is last); assert `argv[-1]` ends with
  `runs/01-run_checks/pid`, and the pid file reads `f"{PID} {TICKS}\n"`.
- `tests/test_tick_crash.py::test_a_crash_after_the_command_spawn_launches_the_process_once`:
  flip `assert not rig.exists("runs/01-run_checks/pid")` to `assert rig.exists(...)` — the
  wrapper writing its own pid is exactly the fix; the rest (spawned once, re-attach) stays.
- `test_tick_budget.py` and `test_tick_reconcile.py` `killed == [PID]` keep passing via the
  fake `start_ticks`; no edit.
Check: `uv run pytest tests/test_stage_command.py tests/test_process.py tests/test_tick_budget.py tests/test_tick_guards.py tests/test_tick_dispatch.py tests/test_tick_crash.py tests/test_tick_reconcile.py -q 2>&1 | tail -1`
→ `passed`, no `failed` / `error`.

## Step 6: close the debt item (same commit as the fix)
- `docs/tech_debt/active/2026-11-10-command-cancel-signals-reused-pid.md`: `Status: resolved`,
  add `Resolved in: this commit (fix(command): verify the pid before cancel signals it)` under
  `Date:` (repo convention, see `resolved/2026-11-09-find-thread-one-bad-thread-aborts.md`).
- `git mv` it into `docs/tech_debt/resolved/`.
- `docs/tech_debt/INDEX.md`: remove the row at line 56 from `## Active`, add
  `- [must] [Command cancel can signal a reused pid](resolved/2026-11-10-command-cancel-signals-reused-pid.md)`
  under `## Resolved`.
Check: `ls docs/tech_debt/resolved/2026-11-10-command-cancel-signals-reused-pid.md && grep -c "Status: resolved" docs/tech_debt/resolved/2026-11-10-command-cancel-signals-reused-pid.md; ls docs/tech_debt/active/2026-11-10-command-cancel-signals-reused-pid.md`
→ path, `1`, `No such file or directory`.

## Step 7: gate and commit
- `bash -o pipefail -c 'make verify 2>&1 | tail -3'; echo "exit=$?"` → `passed`, `exit=0`.
- One commit, Conventional Commits: `fix(command): verify the pid before cancel signals it`.

## Rollback
Single commit: `git revert <sha>` restores the Python-written one-int pid file and the
unconditional cancel. Runs started by the new code leave a two-int pid file; the old
`_read_pid` would read it as `None` and log `no pid to signal` (no wrong kill), so a revert is
safe mid-flight.
