import json
import logging
import re
from collections.abc import Mapping, Sequence
from http.client import HTTPException
from pathlib import Path
from typing import Self
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from code_factory.models import (
    AnsweredQuestion,
    SendReceipt,
    ThreadSpec,
    ThreadStart,
    ThreadState,
    ThreadStatus,
    task_number,
    title_first_word,
)
from code_factory.ports import (
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    ThreadBranchTaken,
    ThreadLookupUncertain,
    ThreadNotFound,
)
from code_factory.process import (
    ProcessError,
    ProcessResult,
    ProcessTimeoutError,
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
MUTATING_OPERATIONS = frozenset({"thread start", "thread send"})
ALREADY_EXISTS_MARKER = "ProjectAlreadyExistsError"
THREAD_GONE_MARKERS = ("is no longer available", "was not found")
UNKNOWN_STATUS_CLIP = 40
FIND_THREAD_SCAN_LIMIT = 50
WAITING_STATUSES = frozenset({"waiting"})
FAILED_STATUSES = frozenset({"failed", "interrupted", "cancelled", "rolled_back"})
BUSY_STATUSES = frozenset({"preparing", "queued", "starting", "running"})
IDLE_STATUSES = frozenset({"idle", "completed"})
DEFAULT_SERVER_URL = "http://127.0.0.1:7331"
PROTOCOL_HEADER = "x-t3-orchestration-protocol"
PROTOCOL_VERSION = "2"
TOKEN_TTL = "2m"
TOKEN_LINE = re.compile(r"[A-Za-z0-9._~+/=-]{40,}")
MAX_TRANSCRIPT_BYTES = 20_000_000
USER_INPUT_ITEM = "user_input_request"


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


class _ListItem(_VendorModel):
    thread_id: str = Field(alias="threadId")
    title: str


class _QuestionOption(_VendorModel):
    label: str


class _Question(_VendorModel):
    options: list[_QuestionOption] = Field(default_factory=list)


class _QuestionAnswer(_VendorModel):
    answers: dict[str, str] = Field(default_factory=dict)


class _UserInputItem(_VendorModel):
    completed_at: AwareDatetime = Field(alias="completedAt")
    questions: list[_Question] = Field(default_factory=list)
    question_answer: _QuestionAnswer = Field(alias="questionAnswer")


class _StartReply(_VendorModel):
    thread_id: str = Field(alias="threadId")
    run_id: str | None = Field(default=None, alias="runId")


class _SendReply(_VendorModel):
    run_id: str = Field(alias="runId")
    delivery: str


_LIST_ADAPTER = TypeAdapter(list[_ListItem])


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
        server_url: str = DEFAULT_SERVER_URL,
    ) -> None:
        self._server_url = server_url.rstrip("/")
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
        # t3 0.1.7 prints this error on stdout, not stderr
        if ALREADY_EXISTS_MARKER in result.stdout or ALREADY_EXISTS_MARKER in result.stderr:
            logger.info("t3 project already exists")
            return
        error = self._failure("project add", result)
        raise error

    def ping(self, checkout: Path) -> None:
        operation = "thread list"
        result = self._run(operation, ["thread", "list", f"--project={checkout}", "--json"])
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        logger.info("t3 reachable")

    def find_thread(self, checkout: Path, branch: str, task_id: str) -> str | None:
        operation = "thread list"
        result = self._run(operation, ["thread", "list", f"--project={checkout}", "--json"])
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        try:
            items = _LIST_ADAPTER.validate_json(result.stdout)[:FIND_THREAD_SCAN_LIMIT]
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        found = self._thread_on_branch(items, branch, task_number(task_id))
        logger.info(
            "t3 thread lookup",
            extra={"branch": branch, "task_id": task_id, "count": len(items), "thread_id": found},
        )
        return found

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        operation = "thread start"
        existing = self.find_thread(checkout, spec.branch, spec.task_id)
        if existing is not None:
            logger.info(
                "t3 branch already has a thread",
                extra={"branch": spec.branch, "thread_id": existing},
            )
            raise ThreadBranchTaken(spec.branch, existing)
        args = [
            "thread",
            "start",
            str(checkout),
            "-",
            f"--title={spec.title}",
            f"--worktree={spec.worktree_base}",
            f"--branch={spec.branch}",
        ]
        if spec.agent is not None:
            args += [f"--provider={spec.agent.provider}", f"--model={spec.agent.model}"]
        result = self._run(operation, [*args, "--json"], stdin_text=message)
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        try:
            reply = _StartReply.model_validate_json(result.stdout)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        logger.info(
            "t3 thread started",
            extra={"thread_id": reply.thread_id, "run_id": reply.run_id, "branch": spec.branch},
        )
        return ThreadStart(thread_id=reply.thread_id, run_id=reply.run_id)

    def send(self, thread_id: str, message: str) -> SendReceipt:
        operation = "thread send"
        result = self._run(
            operation, ["thread", "send", thread_id, "-", "--json"], stdin_text=message
        )
        if result.returncode != 0:
            error = self._failure(operation, result, thread_id)
            raise error
        try:
            reply = _SendReply.model_validate_json(result.stdout)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        logger.info(
            "t3 message sent",
            extra={"thread_id": thread_id, "run_id": reply.run_id, "delivery": reply.delivery},
        )
        return SendReceipt(run_id=reply.run_id)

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

    def answered_questions(self, thread_id: str) -> list[AnsweredQuestion]:
        operation = "thread transcript"
        token = self._read_token()
        entries = self._transcript_entries(operation, thread_id, token)
        answered: list[AnsweredQuestion] = []
        for entry in entries:
            item = entry.get("item")
            if not isinstance(item, dict) or item.get("type") != USER_INPUT_ITEM:
                continue
            try:
                parsed = _UserInputItem.model_validate(item)
            except ValueError:
                continue
            answered.append(
                AnsweredQuestion(
                    options=[o.label for question in parsed.questions for o in question.options],
                    answers=parsed.question_answer.answers,
                    completed_at=parsed.completed_at,
                )
            )
        return sorted(answered, key=lambda question: question.completed_at)

    def _read_token(self) -> str:
        operation = "auth session issue"
        result = self._run(
            operation,
            [
                "auth", "session", "issue", "--scope", "orchestration:read",
                "--ttl", TOKEN_TTL, "--label", "code-factory-gate", "--token-only",
            ],
        )  # fmt: skip
        if result.returncode != 0:
            raise self._failure(operation, result)
        lines = [line.strip() for line in result.stdout.splitlines()]
        tokens = [line for line in lines if TOKEN_LINE.fullmatch(line)]
        if not tokens:
            raise AgentIDEError(operation, "no token in the output")
        return tokens[-1]

    def _transcript_entries(
        self, operation: str, thread_id: str, token: str
    ) -> list[Mapping[str, object]]:
        request = Request(
            f"{self._server_url}/api/orchestration/threads/{quote(thread_id, safe='')}/transcript",
            headers={"Authorization": f"Bearer {token}", PROTOCOL_HEADER: PROTOCOL_VERSION},
        )
        secrets = (*self._secrets, token)
        try:
            with urlopen(request, timeout=self._timeout_seconds) as response:
                body: bytes = response.read(MAX_TRANSCRIPT_BYTES)
        except HTTPError as error:
            status = error.code
            error.close()
            if status == 404:
                raise ThreadNotFound(operation, thread_id) from None
            raise AgentIDEError(operation, f"T3 replied HTTP {status}") from None
        except (URLError, TimeoutError, OSError, HTTPException) as error:
            detail = redact(f"{type(error).__name__}: {error}", secrets)
            raise AgentIDEUnavailable(operation, detail) from None
        try:
            entries = json.loads(body)["items"]
        except ValueError, KeyError, TypeError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        if not isinstance(entries, list):
            raise AgentIDEError(operation, "unexpected output shape")
        return [entry for entry in entries if isinstance(entry, dict)]

    def _thread_on_branch(self, items: Sequence[_ListItem], branch: str, number: str) -> str | None:
        unreadable: list[str] = []
        numbered = [item for item in items if title_first_word(item.title) == number]
        for item in numbered:
            if self._is_on_branch(item, branch, unreadable):
                return item.thread_id
        for item in items:
            if title_first_word(item.title) == branch:
                return item.thread_id
        numbered_ids = {item.thread_id for item in numbered}
        for item in items:
            if item.thread_id not in numbered_ids and self._is_on_branch(item, branch, unreadable):
                return item.thread_id
        if unreadable:
            raise ThreadLookupUncertain(branch, tuple(unreadable))
        return None

    def _is_on_branch(self, item: _ListItem, branch: str, unreadable: list[str]) -> bool:
        try:
            shown = self.show(item.thread_id)
        except ThreadNotFound:
            return False
        except AgentIDEUnavailable, AgentIDEOutcomeUnknown:
            raise
        except AgentIDEError as error:
            logger.warning(
                "t3 thread unreadable",
                extra={"thread_id": item.thread_id, "branch": branch, "error": str(error)},
            )
            unreadable.append(item.thread_id)
            return False
        return shown.branch == branch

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
        except ProcessTimeoutError as error:
            raise self._timeout_failure(operation, error) from None
        except ProcessError as error:
            raise AgentIDEUnavailable(operation, str(error)) from None

    def _timeout_failure(self, operation: str, error: ProcessTimeoutError) -> AgentIDEError:
        if operation not in MUTATING_OPERATIONS:
            return AgentIDEUnavailable(operation, str(error))
        logger.warning("t3 call outcome unknown", extra={"result": operation})
        return AgentIDEOutcomeUnknown(operation, str(error))

    def _failure(
        self, operation: str, result: ProcessResult, thread_id: str | None = None
    ) -> AgentIDEError:
        detail = failure_detail(result, self._secrets)
        if any(marker in result.stderr for marker in UNAVAILABLE_MARKERS):
            return AgentIDEUnavailable(operation, detail)
        if thread_id is not None and any(marker in result.stderr for marker in THREAD_GONE_MARKERS):
            return ThreadNotFound(operation, thread_id)
        return AgentIDEError(operation, detail)
