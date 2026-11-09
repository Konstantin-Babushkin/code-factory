import logging
import subprocess
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_DETAIL_CHARS = 500
REDACTED = "***"
NO_OUTPUT = "no output"
SECRET_NAME_SUFFIXES = ("_TOKEN", "_KEY", "_SECRET", "_PASSWORD")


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
    stdin_kwargs = {"stdin": subprocess.DEVNULL} if stdin_text is None else {"input": stdin_text}
    started = time.monotonic()
    try:
        completed = subprocess.run(
            list(argv),
            cwd=cwd,
            env=dict(env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **stdin_kwargs,
        )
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
            "exit_code": completed.returncode,
            "duration_ms": int(duration_seconds * 1000),
        },
    )
    return ProcessResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        duration_seconds=duration_seconds,
    )


def redact(text: str, secrets: Iterable[str]) -> str:
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return text


def secret_values(environ: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        environ[name]
        for name in sorted(environ)
        if name.endswith(SECRET_NAME_SUFFIXES) and environ[name]
    )


def failure_detail(result: ProcessResult, secrets: Iterable[str]) -> str:
    text = result.stderr.strip() or result.stdout.strip() or NO_OUTPUT
    return redact(text, secrets)[:MAX_DETAIL_CHARS]


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
