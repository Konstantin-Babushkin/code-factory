import contextlib
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from test_stage_command import BASE_ENVIRON, ctx_of, is_alive, setup_dirs, wait_until

from code_factory.process import kill_group, spawn_detached
from code_factory.stages.command import (
    EXIT_FILE,
    PID_FILE,
    CommandExecutor,
    spawn_with_env,
)


class SimulatedCrashError(Exception):
    pass


def start_ticks(pid: int) -> int:
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    return int(stat.rsplit(")", 1)[1].split()[19])


def pid_line(run_dir: Path) -> list[int] | None:
    path = run_dir / PID_FILE
    if not path.is_file():
        return None
    parts = path.read_text(encoding="utf-8").split()
    return [int(p) for p in parts] if len(parts) == 2 else None


def fresh(name: str) -> tuple[Path, Path]:
    root = Path(tempfile.mkdtemp(prefix=f"t0015-{name}-"))
    return setup_dirs(root)


def started_run(name: str) -> tuple[CommandExecutor, object, Path, int]:
    run_dir, worktree = fresh(name)
    ctx = ctx_of(run_dir, worktree, run="sleep 30")
    executor = CommandExecutor(environ=BASE_ENVIRON)
    executor.start(ctx)
    assert wait_until(lambda: pid_line(run_dir) is not None), "no pid file"
    line = pid_line(run_dir)
    assert line is not None
    return executor, ctx, run_dir, line[0]


def pid_file_format() -> str:
    executor, ctx, run_dir, pid = started_run("format")
    line = pid_line(run_dir)
    ok = line is not None and line[1] == start_ticks(pid)
    executor.cancel(ctx)
    return f"pid_file_format {'ok' if ok else 'BAD'}"


def matching_start_is_killed() -> str:
    executor, ctx, _, pid = started_run("match")
    executor.cancel(ctx)
    return f"matching_start_killed {wait_until(lambda: not is_alive(pid))}"


def reused_pid_is_spared() -> str:
    executor, ctx, run_dir, pid = started_run("reused")
    real = start_ticks(pid)
    (run_dir / PID_FILE).write_text(f"{pid} {real + 1}\n", encoding="utf-8")
    executor.cancel(ctx)
    time.sleep(0.5)
    spared = is_alive(pid)
    kill_group(pid)
    return f"reused_pid_spared {spared}"


def legacy_pid_file_is_spared() -> str:
    executor, ctx, run_dir, pid = started_run("legacy")
    (run_dir / PID_FILE).write_text(f"{pid}\n", encoding="utf-8")
    executor.cancel(ctx)
    time.sleep(0.5)
    spared = is_alive(pid)
    kill_group(pid)
    return f"legacy_pid_file_spared {spared}"


def finished_run_is_not_signalled() -> str:
    run_dir, worktree = fresh("finished")
    bystander = spawn_detached(("sleep", "30"), env=BASE_ENVIRON)
    assert wait_until(lambda: is_alive(bystander))
    (run_dir / PID_FILE).write_text(f"{bystander} {start_ticks(bystander)}\n", encoding="utf-8")
    (run_dir / EXIT_FILE).write_text("0\n", encoding="utf-8")
    CommandExecutor(environ=BASE_ENVIRON).cancel(ctx_of(run_dir, worktree))
    time.sleep(0.5)
    spared = is_alive(bystander)
    kill_group(bystander)
    return f"finished_run_not_signalled {spared}"


def crash_after_spawn_is_cancellable() -> str:
    run_dir, worktree = fresh("crash")
    ctx = ctx_of(run_dir, worktree, run="sleep 30")

    def crashing_spawn(argv, env):  # type: ignore[no-untyped-def]
        spawn_with_env(argv, env)
        raise SimulatedCrashError

    with contextlib.suppress(SimulatedCrashError):
        CommandExecutor(environ=BASE_ENVIRON, spawn=crashing_spawn).start(ctx)
    written = wait_until(lambda: pid_line(run_dir) is not None)
    if not written:
        return "crash_after_spawn_cancellable False"
    line = pid_line(run_dir)
    assert line is not None
    CommandExecutor(environ=BASE_ENVIRON).cancel(ctx)
    return f"crash_after_spawn_cancellable {wait_until(lambda: not is_alive(line[0]))}"


if __name__ == "__main__":
    os.environ.setdefault("LANG", "C.UTF-8")
    for check in (
        pid_file_format,
        matching_start_is_killed,
        reused_pid_is_spared,
        legacy_pid_file_is_spared,
        finished_run_is_not_signalled,
        crash_after_spawn_is_cancellable,
    ):
        print(check())
