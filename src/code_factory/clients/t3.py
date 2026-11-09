import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

from code_factory.ports import AgentIDEError, AgentIDEUnavailable
from code_factory.process import ProcessError, ProcessResult, failure_detail, run, secret_values

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0
PROGRAM = ("t3",)
CHILD_ENV_KEYS = ("PATH", "HOME")
UNAVAILABLE_MARKERS = ("No running T3 Code server", "Could not reach the T3 Code server")
ALREADY_EXISTS_MARKER = "ProjectAlreadyExistsError"


class T3Client:
    def __init__(
        self,
        argv_prefix: Sequence[str],
        *,
        env: Mapping[str, str],
        timeout_seconds: float,
        secrets: Sequence[str] = (),
    ) -> None:
        self._argv_prefix = tuple(argv_prefix)
        self._env = dict(env)
        self._timeout_seconds = timeout_seconds
        self._secrets = tuple(secrets)

    @classmethod
    def from_environ(
        cls, environ: Mapping[str, str], *, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> Self:
        env = {key: environ[key] for key in CHILD_ENV_KEYS if key in environ}
        return cls(
            PROGRAM, env=env, timeout_seconds=timeout_seconds, secrets=secret_values(environ)
        )

    def ensure_project(self, checkout: Path) -> None:
        result = self._run("project add", ["project", "add", str(checkout)])
        if result.returncode == 0:
            logger.info("t3 project added")
            return
        if ALREADY_EXISTS_MARKER in result.stderr:
            logger.info("t3 project already exists")
            return
        error = self._failure("project add", result)
        raise error

    def _run(
        self, operation: str, args: Sequence[str], stdin_text: str | None = None
    ) -> ProcessResult:
        try:
            return run(
                [*self._argv_prefix, *args],
                cwd=None,
                env=self._env,
                timeout=self._timeout_seconds,
                stdin_text=stdin_text,
            )
        except ProcessError as error:
            raise AgentIDEUnavailable(operation, str(error)) from None

    def _failure(self, operation: str, result: ProcessResult) -> AgentIDEError:
        detail = failure_detail(result, self._secrets)
        if any(marker in result.stderr for marker in UNAVAILABLE_MARKERS):
            return AgentIDEUnavailable(operation, detail)
        return AgentIDEError(operation, detail)
