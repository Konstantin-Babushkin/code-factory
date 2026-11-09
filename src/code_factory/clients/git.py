import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

from code_factory.models import Clean, Conflict
from code_factory.process import (
    ProcessError,
    ProcessResult,
    failure_detail,
    redact,
    run,
    secret_values,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 300.0
PROGRAM = ("git",)
CHILD_ENV_KEYS = ("PATH", "HOME")
NON_INTERACTIVE_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true"}
REMOTE = "origin"
CONFLICT_MARKERS = ("<<<<<<<", ">>>>>>>")
REBASE_STATE_DIRS = ("rebase-merge", "rebase-apply")


class GitError(Exception):
    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"git {operation} failed: {detail}")
        self.operation = operation
        self.detail = detail


class PushRejected(GitError):
    def __init__(self, branch: str, detail: str) -> None:
        super().__init__("push", detail)
        self.branch = branch


class GitClient:
    def __init__(
        self,
        argv_prefix: Sequence[str],
        *,
        env: Mapping[str, str],
        timeout_seconds: float,
        secrets: Sequence[str] = (),
    ) -> None:
        self._argv_prefix = tuple(argv_prefix)
        self._env = {**env, **NON_INTERACTIVE_ENV}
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

    def rebase_in_progress(self, worktree: Path) -> bool:
        for state_dir in REBASE_STATE_DIRS:
            result = self._run("rev-parse", worktree, ["rev-parse", "--git-path", state_dir])
            if result.returncode != 0:
                raise self._failure("rev-parse", result)
            if (worktree / result.stdout.strip()).is_dir():
                return True
        return False

    def rebase(self, worktree: Path, base_ref: str) -> Clean | Conflict:
        self._ref(base_ref, "rebase")
        result = self._run("rebase", worktree, ["rebase", base_ref])
        if result.returncode != 0:
            raise self._failure("rebase", result)
        logger.info("git rebase finished", extra={"result": "clean"})
        return Clean()

    def _run(self, operation: str, path: Path, args: Sequence[str]) -> ProcessResult:
        try:
            return run(
                (*self._argv_prefix, "-C", str(path), *args),
                cwd=None,
                env=self._env,
                timeout=self._timeout_seconds,
            )
        except ProcessError as error:
            raise GitError(operation, redact(str(error), self._secrets)) from None

    def _failure(self, operation: str, result: ProcessResult) -> GitError:
        return GitError(operation, failure_detail(result, self._secrets))

    def _ref(self, value: str, operation: str) -> None:
        if not value or value.startswith("-"):
            raise GitError(operation, "invalid ref")
