import logging
import shutil
import socket
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from code_factory.e2e import NoSuiteConfigured, Rejected, RunSuite, Waived, decide_e2e
from code_factory.fsutil import write_text_atomic
from code_factory.models import Outcome, RunFacts, RunLease
from code_factory.ports import SourceControl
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
E2E_ARTIFACTS_DIR = "e2e_artifacts"
COMMAND_ENV_KEYS = ("PATH", "HOME", "LANG")
TAIL_CHARS = 4000
RETRY_MARKER = "--- retry ---"
ERROR_UNREADABLE_EXIT = "unreadable exit code"
ERROR_NO_WORKTREE = "no worktree yet"
ERROR_NO_BASE_SHA = "no base sha to diff the declared e2e tests against"
ERROR_NO_E2E_DECLARATION = "no e2e declaration from the spec"
ERROR_NO_SUITE = "e2e tests are declared but target.e2e_command is not configured"
E2E_PORT_ENV = "CF_E2E_PORT"
E2E_HOST = "127.0.0.1"
EXIT_OK = 0
EXIT_REJECTED = 1
EXIT_CANNOT_CHANGE_DIRECTORY = 127

WRAPPER_RUN = f"""\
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
"""
WRAPPER_RETRY = f"""\
if [ "$status" -ne 0 ]; then
  printf '\\n%s\\n' '{RETRY_MARKER}' >> "$2"
  sh -c "$1" >> "$2" 2>&1
  status=$?
fi
"""
WRAPPER_EXIT = """\
echo "$status" > "$3.tmp"
mv "$3.tmp" "$3"
"""
WRAPPER_SCRIPT = WRAPPER_RUN + WRAPPER_RETRY + WRAPPER_EXIT
# a re-run of a failed e2e would hide flakiness (L48)
SINGLE_RUN_WRAPPER_SCRIPT = WRAPPER_RUN + WRAPPER_EXIT

type Spawn = Callable[[Sequence[str], Mapping[str, str]], int]
type Kill = Callable[[int], bool]
type StartTicks = Callable[[int], int | None]


def spawn_with_env(argv: Sequence[str], env: Mapping[str, str]) -> int:
    return spawn_detached(argv, env=env)


class CommandExecutor:
    def __init__(
        self,
        *,
        source_control: SourceControl,
        environ: Mapping[str, str],
        spawn: Spawn = spawn_with_env,
        kill: Kill = kill_group,
        start_ticks: StartTicks = process_start_ticks,
    ) -> None:
        self.source_control = source_control
        self.environ = environ
        self.spawn = spawn
        self.kill = kill
        self.start_ticks = start_ticks

    def prepare(self, ctx: StageContext) -> RunIntent:
        worktree = self.workdir(ctx)
        if worktree is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_WORKTREE)
        if ctx.stage.e2e:
            self._e2e_action(ctx, worktree)
        return RunIntent()

    def start(self, ctx: StageContext) -> Started:
        worktree = self.workdir(ctx)
        if worktree is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_WORKTREE)
        if any((ctx.run_dir / name).exists() for name in (STARTED_FILE, PID_FILE, EXIT_FILE)):
            logger.info("command re-attached", extra=_log_extra(ctx))
            return Started(ctx.run, RunFacts())
        if not ctx.stage.e2e:
            argv = _wrapper_argv(ctx, worktree, WRAPPER_SCRIPT, _command_of(ctx))
            self._spawn(ctx, argv, self._child_env())
            return Started(ctx.run, RunFacts())
        match self._e2e_action(ctx, worktree):
            case RunSuite(command=command):
                argv = _wrapper_argv(ctx, worktree, SINGLE_RUN_WRAPPER_SCRIPT, command)
                self._spawn(ctx, argv, {**self._child_env(), E2E_PORT_ENV: str(free_port())})
            case Waived(reason=reason):
                _record_result(ctx, f"waived: {reason}\n", EXIT_OK)
                logger.info("e2e waived", extra=_log_extra(ctx))
            case Rejected(reason=reason):
                _record_result(ctx, f"{reason}\n", EXIT_REJECTED)
                logger.info("e2e rejected", extra=_log_extra(ctx))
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
        if ctx.stage.e2e and (ctx.run_dir / STARTED_FILE).exists():
            self._keep_e2e_artifacts(ctx)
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

    def _e2e_action(self, ctx: StageContext, worktree: Path) -> RunSuite | Waived | Rejected:
        if ctx.e2e is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_E2E_DECLARATION)
        if ctx.task.base_sha is None:
            raise StageSetupError(ctx.stage.name, ERROR_NO_BASE_SHA)
        changed = self.source_control.changed_files(worktree, ctx.task.base_sha)
        action = decide_e2e(ctx.e2e, changed, ctx.config.target.e2e_command)
        if isinstance(action, NoSuiteConfigured):
            raise StageSetupError(ctx.stage.name, ERROR_NO_SUITE)
        return action

    def _keep_e2e_artifacts(self, ctx: StageContext) -> None:
        artifacts_dir = ctx.config.target.e2e_artifacts_dir
        worktree = self.workdir(ctx)
        if artifacts_dir is None or worktree is None:
            return
        try:
            _copy_evidence(worktree, artifacts_dir, ctx.run_dir / E2E_ARTIFACTS_DIR, ctx)
        except OSError as error:
            logger.warning(
                "e2e artifacts copy failed", extra={**_log_extra(ctx), "error": str(error)}
            )

    def _spawn(self, ctx: StageContext, argv: Sequence[str], env: Mapping[str, str]) -> None:
        started_marker = ctx.run_dir / STARTED_FILE
        write_text_atomic(started_marker, "")
        try:
            pid = self.spawn(argv, env)
        except ProcessStartError:
            started_marker.unlink(missing_ok=True)
            raise
        logger.info("command started", extra={**_log_extra(ctx), "pid": pid})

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


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((E2E_HOST, 0))
        port: int = probe.getsockname()[1]
    return port


def _copy_evidence(
    worktree: Path, artifacts_dir: str, destination: Path, ctx: StageContext
) -> None:
    source = worktree / artifacts_dir
    if not source.is_dir():
        logger.info("e2e artifacts dir missing", extra=_log_extra(ctx))
        return
    if not source.resolve().is_relative_to(worktree.resolve()):
        logger.warning("e2e artifacts dir outside worktree", extra=_log_extra(ctx))
        return
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, ignore=_skip_symlinks)
    file_count = sum(1 for kept in destination.rglob("*") if kept.is_file())
    logger.info(
        "e2e artifacts kept",
        extra={**_log_extra(ctx), "destination": str(destination), "count": file_count},
    )


def _skip_symlinks(directory: str, names: list[str]) -> list[str]:
    return [name for name in names if (Path(directory) / name).is_symlink()]


def _record_result(ctx: StageContext, log_text: str, exit_code: int) -> None:
    write_text_atomic(ctx.run_dir / LOG_FILE, log_text)
    write_text_atomic(ctx.run_dir / EXIT_FILE, f"{exit_code}\n")


def _wrapper_argv(ctx: StageContext, worktree: Path, script: str, command: str) -> tuple[str, ...]:
    return (
        "sh",
        "-c",
        script,
        "cf-command",
        command,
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
