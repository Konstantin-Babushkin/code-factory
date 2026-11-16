import errno
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from code_factory import jobguard
from code_factory.redaction import REDACTED as REDACTED
from code_factory.redaction import redact as redact

logger = logging.getLogger(__name__)

MAX_DETAIL_CHARS = 500
NO_OUTPUT = "no output"
SECRET_NAME_SUFFIXES = ("_TOKEN", "_KEY", "_SECRET", "_PASSWORD")
GUARD_STOP_GRACE_SECONDS = 10.0


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float


class ProcessError(Exception):
    pass


class ProcessTimeoutError(ProcessError):
    def __init__(self, command: str, timeout_seconds: float) -> None:
        super().__init__(f"{command} timed out after {timeout_seconds}s")
        self.command = command
        self.timeout_seconds = timeout_seconds


class ProcessStartError(ProcessError):
    def __init__(self, command: str, reason: str) -> None:
        super().__init__(f"cannot start {command}: {reason}")
        self.command = command
        self.reason = reason


def run(
    argv: Sequence[str],
    *,
    cwd: Path | None,
    env: Mapping[str, str],
    timeout: float,
    stdin_text: str | None = None,
) -> ProcessResult:
    program = Path(argv[0]).name
    if cwd is not None and not cwd.is_dir():
        logger.warning("process failed to start", extra={"command": program})
        raise ProcessStartError(program, f"working directory not found: {cwd}")
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(stdin_text, timeout=timeout)
        except BaseException:
            _kill_process_group(process)
            raise
    except subprocess.TimeoutExpired:
        logger.warning(
            "process timed out",
            extra={"command": program, "duration_ms": _elapsed_ms(started)},
        )
        raise ProcessTimeoutError(program, timeout) from None
    except OSError as error:
        logger.warning(
            "process failed to start",
            extra={"command": program, "duration_ms": _elapsed_ms(started)},
        )
        raise ProcessStartError(program, error.strerror or type(error).__name__) from None
    duration_seconds = time.monotonic() - started
    logger.info(
        "process finished",
        extra={
            "command": program,
            "exit_code": process.returncode,
            "duration_ms": int(duration_seconds * 1000),
        },
    )
    return ProcessResult(
        returncode=process.returncode,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=duration_seconds,
    )


def run_attached(argv: Sequence[str], *, env: Mapping[str, str], timeout: float) -> int:
    program = Path(argv[0]).name
    started = time.monotonic()
    try:
        _require_executable(argv[0], env)
        process = subprocess.Popen(
            [sys.executable, "-m", jobguard.__name__, "--", *argv],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            returncode = process.wait(timeout=timeout)
        except BaseException:
            _stop_guarded_job(process)
            raise
    except subprocess.TimeoutExpired:
        logger.warning(
            "process timed out",
            extra={"command": program, "duration_ms": _elapsed_ms(started)},
        )
        raise ProcessTimeoutError(program, timeout) from None
    except OSError as error:
        logger.warning(
            "process failed to start",
            extra={"command": program, "duration_ms": _elapsed_ms(started)},
        )
        raise ProcessStartError(program, error.strerror or type(error).__name__) from None
    logger.info(
        "process finished",
        extra={
            "command": program,
            "exit_code": returncode,
            "duration_ms": _elapsed_ms(started),
        },
    )
    return returncode


def spawn_detached(argv: Sequence[str], *, env: Mapping[str, str]) -> int:
    program = Path(argv[0]).name
    null = os.devnull
    file_actions = [
        (os.POSIX_SPAWN_OPEN, 0, null, os.O_RDONLY, 0),
        (os.POSIX_SPAWN_OPEN, 1, null, os.O_WRONLY, 0),
        (os.POSIX_SPAWN_OPEN, 2, null, os.O_WRONLY, 0),
    ]
    try:
        pid = os.posix_spawnp(
            argv[0], list(argv), dict(env), setpgroup=0, file_actions=file_actions
        )
    except OSError as error:
        logger.warning("process failed to start", extra={"command": program})
        raise ProcessStartError(program, error.strerror or type(error).__name__) from None
    logger.info("process spawned", extra={"command": program, "pid": pid})
    return pid


def kill_group(pid: int) -> bool:
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        logger.info("process group already gone", extra={"pid": pid})
        return False
    logger.info("process group signalled", extra={"pid": pid})
    return True


# field 22 of /proc/<pid>/stat, counted after "pid (comm)"
START_TICKS_FIELD = 19


def process_start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    return int(stat.rsplit(")", 1)[1].split()[START_TICKS_FIELD])


def secret_values(environ: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        environ[name]
        for name in sorted(environ)
        if name.endswith(SECRET_NAME_SUFFIXES) and environ[name]
    )


def failure_detail(result: ProcessResult, secrets: Iterable[str]) -> str:
    text = result.stderr.strip() or result.stdout.strip() or NO_OUTPUT
    return redact(text, secrets)[:MAX_DETAIL_CHARS]


def _kill_process_group(process: subprocess.Popen[str] | subprocess.Popen[bytes]) -> None:
    # helpers such as git-remote-https or ssh share the group and would outlive the child
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        logger.info("process group already gone", extra={"pid": process.pid})
    process.communicate()


def _require_executable(program: str, env: Mapping[str, str]) -> None:
    # the guard, not this process, execs the job, so a missing program must be caught here
    if "/" in program:
        path = Path(program)
        if not path.exists():
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
        if not os.access(path, os.X_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
    elif shutil.which(program, path=env.get("PATH")) is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))


def _stop_guarded_job(guard: subprocess.Popen[bytes]) -> None:
    guard.terminate()
    try:
        guard.wait(timeout=GUARD_STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        logger.warning("job guard did not stop in time", extra={"pid": guard.pid})
    _kill_process_group(guard)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
