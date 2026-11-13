import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from code_factory.fsutil import write_text_atomic
from code_factory.models import Outcome, RunFacts, RunLease
from code_factory.process import (
    ProcessStartError,
    kill_group,
    process_start_ticks,
    redact,
    secret_values,
    spawn_detached,
)
from code_factory.reports import VerifyLog
from code_factory.stages.registry import (
    Finished,
    PollResult,
    RunError,
    RunIntent,
    Running,
    StageContext,
    StageSetupError,
    Started,
)

logger = logging.getLogger(__name__)

STARTED_FILE = "command.started"
PID_FILE = "pid"
LOG_FILE = "verify.log"
EXIT_FILE = "exit_code"
COMMAND_ENV_KEYS = ("PATH", "HOME", "LANG")
TAIL_CHARS = 4000
RETRY_MARKER = "--- retry ---"
ERROR_UNREADABLE_EXIT = "unreadable exit code"
ERROR_NO_WORKTREE = "no worktree yet"
EXIT_CANNOT_CHANGE_DIRECTORY = 127

WRAPPER_SCRIPT = f"""\
echo "$$ $(cut -d ' ' -f 22 /proc/$$/stat)" > "$5.tmp"
mv "$5.tmp" "$5"
: > "$2"
if ! cd "$4"; then
  echo {EXIT_CANNOT_CHANGE_DIRECTORY} > "$3.tmp"
  mv "$3.tmp" "$3"
  exit 0
fi
sh -c "$1" > "$2" 2>&1
status=$?
if [ "$status" -ne 0 ]; then
  printf '\\n%s\\n' '{RETRY_MARKER}' >> "$2"
  sh -c "$1" >> "$2" 2>&1
  status=$?
fi
echo "$status" > "$3.tmp"
mv "$3.tmp" "$3"
"""

type Spawn = Callable[[Sequence[str], Mapping[str, str]], int]
type Kill = Callable[[int], bool]
type StartTicks = Callable[[int], int | None]


def spawn_with_env(argv: Sequence[str], env: Mapping[str, str]) -> int:
    return spawn_detached(argv, env=env)


class CommandExecutor:
    def __init__(
        self,
        *,
        environ: Mapping[str, str],
        spawn: Spawn = spawn_with_env,
        kill: Kill = kill_group,
        start_ticks: StartTicks = process_start_ticks,
    ) -> None:
        self.environ = environ
        self.spawn = spawn
        self.kill = kill
        self.start_ticks = start_ticks

    def prepare(self, ctx: StageContext) -> RunIntent:
        if self.workdir(ctx) is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_WORKTREE)
        return RunIntent()

    def start(self, ctx: StageContext) -> Started:
        worktree = self.workdir(ctx)
        if worktree is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_WORKTREE)
        if any((ctx.run_dir / name).exists() for name in (STARTED_FILE, PID_FILE, EXIT_FILE)):
            logger.info("command re-attached", extra=_log_extra(ctx))
            return Started(ctx.run, RunFacts())
        started_marker = ctx.run_dir / STARTED_FILE
        write_text_atomic(started_marker, "")
        try:
            pid = self.spawn(_wrapper_argv(ctx, worktree), self._child_env())
        except ProcessStartError:
            started_marker.unlink(missing_ok=True)
            raise
        logger.info("command started", extra={**_log_extra(ctx), "pid": pid})
        return Started(ctx.run, RunFacts())

    def poll(self, ctx: StageContext) -> PollResult:
        exit_file = ctx.run_dir / EXIT_FILE
        if not exit_file.is_file():
            return Running(self._with_heartbeat(ctx), RunFacts())
        try:
            exit_code = int(exit_file.read_text(encoding="utf-8").strip())
        except ValueError, UnicodeDecodeError:
            logger.warning(ERROR_UNREADABLE_EXIT, extra=_log_extra(ctx))
            return RunError(ERROR_UNREADABLE_EXIT)
        logger.info("command finished", extra={**_log_extra(ctx), "exit_code": exit_code})
        report = VerifyLog(
            outcome=Outcome.OK if exit_code == 0 else Outcome.FAIL,
            exit_code=exit_code,
            output_tail=self._output_tail(ctx.run_dir / LOG_FILE),
        )
        return Finished(report, RunFacts())

    def cancel(self, ctx: StageContext) -> None:
        if (ctx.run_dir / EXIT_FILE).exists():
            logger.info("command already finished", extra=_log_extra(ctx))
            return
        recorded = _read_pid(ctx.run_dir / PID_FILE)
        if recorded is None:
            logger.warning("no pid to signal", extra=_log_extra(ctx))
            return
        pid, recorded_ticks = recorded
        if self.start_ticks(pid) != recorded_ticks:
            logger.warning("pid is no longer the command", extra={**_log_extra(ctx), "pid": pid})
            return
        self.kill(pid)

    def workdir(self, ctx: StageContext) -> Path | None:
        return ctx.task.worktree

    def _child_env(self) -> dict[str, str]:
        return {name: self.environ[name] for name in COMMAND_ENV_KEYS if name in self.environ}

    def _output_tail(self, log_path: Path) -> str:
        text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        return redact(text, secret_values(self.environ))[-TAIL_CHARS:]

    def _with_heartbeat(self, ctx: StageContext) -> RunLease:
        log_path = ctx.run_dir / LOG_FILE
        if not log_path.is_file():
            return ctx.run.model_copy(update={"heartbeat_at": ctx.run.sent_at})
        modified = datetime.fromtimestamp(log_path.stat().st_mtime, UTC)
        return ctx.run.model_copy(update={"heartbeat_at": modified})


def _command_of(ctx: StageContext) -> str:
    return ctx.stage.run or ctx.config.target.verify_command


def _wrapper_argv(ctx: StageContext, worktree: Path) -> tuple[str, ...]:
    return (
        "sh",
        "-c",
        WRAPPER_SCRIPT,
        "cf-command",
        _command_of(ctx),
        str(ctx.run_dir / LOG_FILE),
        str(ctx.run_dir / EXIT_FILE),
        str(worktree),
        str(ctx.run_dir / PID_FILE),
    )


def _read_pid(pid_file: Path) -> tuple[int, int] | None:
    if not pid_file.is_file():
        return None
    try:
        fields = pid_file.read_text(encoding="utf-8").split()
        if len(fields) != 2:
            return None
        return int(fields[0]), int(fields[1])
    except ValueError, UnicodeDecodeError:
        return None


def _log_extra(ctx: StageContext) -> dict[str, str | int]:
    return {
        "task_id": ctx.task.id,
        "stage": ctx.stage.name,
        "attempt": ctx.task.attempt,
        "run_id": ctx.run.id,
        "run_dir": str(ctx.run_dir),
    }
