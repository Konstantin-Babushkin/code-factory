import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from code_factory.models import ThreadState, ThreadStatus
from code_factory.ports import AgentIDEError, AgentIDEUnavailable, ThreadNotFound
from code_factory.process import (
    ProcessError,
    ProcessResult,
    failure_detail,
    redact,
    run,
    secret_values,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0
PROGRAM = ("t3",)
CHILD_ENV_KEYS = ("PATH", "HOME")
UNAVAILABLE_MARKERS = ("No running T3 Code server", "Could not reach the T3 Code server")
ALREADY_EXISTS_MARKER = "ProjectAlreadyExistsError"
THREAD_GONE_MARKERS = ("is no longer available", "was not found")
UNKNOWN_STATUS_CLIP = 40
WAITING_STATUSES = frozenset({"waiting"})
FAILED_STATUSES = frozenset({"failed", "interrupted", "cancelled", "rolled_back"})
BUSY_STATUSES = frozenset({"preparing", "queued", "starting", "running"})
IDLE_STATUSES = frozenset({"idle", "completed"})


class _VendorModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)


class _Message(_VendorModel):
    text: str


class _ThreadDetail(_VendorModel):
    thread_id: str = Field(alias="threadId")
    status: str
    latest_run_id: str | None = Field(default=None, alias="latestRunId")
    active_run_id: str | None = Field(default=None, alias="activeRunId")
    pending_request_count: int = Field(alias="pendingRequestCount")
    branch: str | None = None
    worktree_path: str | None = Field(default=None, alias="worktreePath")
    updated_at: AwareDatetime = Field(alias="updatedAt")
    link: str | None = None


class _ShowReply(_VendorModel):
    thread: _ThreadDetail
    messages: list[_Message]


class _UnknownStatusError(Exception):
    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


def _thread_status(
    status: str, active_run_id: str | None, pending_request_count: int
) -> ThreadStatus:
    if pending_request_count > 0 or status in WAITING_STATUSES:
        return ThreadStatus.WAITING_FOR_ANSWER
    if status in FAILED_STATUSES:
        return ThreadStatus.FAILED
    if active_run_id is not None or status in BUSY_STATUSES:
        return ThreadStatus.BUSY
    if status in IDLE_STATUSES:
        return ThreadStatus.IDLE
    raise _UnknownStatusError(status)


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

    def show(self, thread_id: str) -> ThreadState:
        operation = "thread show"
        result = self._run(operation, ["thread", "show", thread_id, "--json", "--messages=1"])
        if result.returncode != 0:
            error = self._failure(operation, result, thread_id)
            raise error
        try:
            reply = _ShowReply.model_validate_json(result.stdout)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        detail = reply.thread
        try:
            status = _thread_status(
                detail.status, detail.active_run_id, detail.pending_request_count
            )
        except _UnknownStatusError as unknown:
            clipped = redact(unknown.status, self._secrets)[:UNKNOWN_STATUS_CLIP]
            raise AgentIDEError(operation, f"unknown thread status {clipped}") from None
        return ThreadState(
            thread_id=detail.thread_id,
            status=status,
            last_activity=detail.updated_at,
            last_message=reply.messages[-1].text if reply.messages else None,
            branch=detail.branch,
            worktree_path=Path(detail.worktree_path) if detail.worktree_path else None,
            latest_run_id=detail.latest_run_id,
            active_run_id=detail.active_run_id,
            link=detail.link,
        )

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

    def _failure(
        self, operation: str, result: ProcessResult, thread_id: str | None = None
    ) -> AgentIDEError:
        detail = failure_detail(result, self._secrets)
        if any(marker in result.stderr for marker in UNAVAILABLE_MARKERS):
            return AgentIDEUnavailable(operation, detail)
        if thread_id is not None and any(marker in result.stderr for marker in THREAD_GONE_MARKERS):
            return ThreadNotFound(operation, thread_id)
        return AgentIDEError(operation, detail)
