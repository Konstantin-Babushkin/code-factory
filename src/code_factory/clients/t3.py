import base64
import hashlib
import itertools
import json
import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from secrets import token_hex, token_urlsafe
from typing import Self
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from code_factory.models import (
    AnsweredQuestion,
    MetadataFailure,
    Organize,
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
    ThreadMetadataUnavailable,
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
THREAD_START = "thread start"
THREAD_SEND = "thread send"
MUTATING_OPERATIONS = frozenset({THREAD_START, THREAD_SEND})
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
MCP_PATH = "/mcp"
REGISTER_PATH = "/oauth/mcp/register"
DECISION_PATH = "/oauth/mcp/decision"
TOKEN_PATH = "/oauth/mcp/token"
REDIRECT_URI = "http://127.0.0.1:9/callback"
MCP_PROTOCOL_VERSION = "2025-06-18"
MCP_SESSION_HEADER = "mcp-session-id"
RENAME_TOOL = "t3_thread_update"
ORGANIZE_TOOL = "t3_thread_organize"
MCP_ACCEPT = "application/json, text/event-stream"
MCP_ERROR_CLIP = 200
MAX_REPLY_BYTES = 2_000_000
REMINT_BEFORE = timedelta(days=3)
MINT_RETRY_EVERY = timedelta(hours=1)
TOKEN_FILE_MODE = 0o600
CLIENT_NAME_PREFIX = "code-factory-"
HTTP_OK = 200
HTTP_REDIRECT = 300
HTTP_UNAUTHORIZED = 401
HTTP_NOT_FOUND = 404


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


class _RegisterReply(_VendorModel):
    client_id: str


class _PairingOutput(_VendorModel):
    credential: str


class _DecisionReply(_VendorModel):
    redirect_to: str = Field(alias="redirectTo")


class _TokenReply(_VendorModel):
    access_token: str
    expires_in: int


class _SessionClient(_VendorModel):
    label: str


class _SessionItem(_VendorModel):
    session_id: str = Field(alias="sessionId")
    client: _SessionClient


class _ToolContent(_VendorModel):
    text: str


class _ToolResult(_VendorModel):
    content: list[_ToolContent] = Field(default_factory=list)
    is_error: bool = Field(default=False, alias="isError")


class _RpcError(_VendorModel):
    message: str


class _RpcReply(_VendorModel):
    result: _ToolResult | None = None
    error: _RpcError | None = None


class _StoredToken(_VendorModel):
    access_token: str | None = None
    expires_at: AwareDatetime | None = None
    session_id: str | None = None
    client_id: str | None = None
    client_name: str | None = None
    mint_failed_at: AwareDatetime | None = None
    last_attempt_at: AwareDatetime | None = None
    last_error: str | None = None
    mint_attempts: int = 0


@dataclass(frozen=True)
class _HttpReply:
    status: int
    headers: Mapping[str, str]
    body: bytes


@dataclass(frozen=True)
class _Minted:
    access_token: str
    expires_at: datetime
    client_id: str
    session_id: str | None
    client_name: str


class _TokenRejected(Exception):
    pass


_LIST_ADAPTER = TypeAdapter(list[_ListItem])
_SESSION_LIST_ADAPTER = TypeAdapter(list[_SessionItem])


def register_body(client_name: str) -> dict[str, object]:
    return {
        "client_name": client_name,
        "redirect_uris": [REDIRECT_URI],
        "token_endpoint_auth_method": "none",
    }


def decision_body(
    *, client_id: str, challenge: str, state: str, resource: str, pairing_code: str
) -> dict[str, object]:
    return {
        "authorization": {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "resource": resource,
        },
        "decision": {"_tag": "pairing-code", "access": "full-access", "code": pairing_code},
    }


def token_form(*, code: str, client_id: str, verifier: str, resource: str) -> dict[str, str]:
    return {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "code_verifier": verifier,
        "resource": resource,
    }


def _rpc_body(request_id: int, method: str, params: dict[str, object]) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def initialize_body(request_id: int) -> dict[str, object]:
    return _rpc_body(
        request_id,
        "initialize",
        {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "code-factory", "version": "0"},
        },
    )


def _tool_body(request_id: int, tool: str, arguments: dict[str, object]) -> dict[str, object]:
    return _rpc_body(request_id, "tools/call", {"name": tool, "arguments": arguments})


def rename_body(request_id: int, thread_id: str, title: str) -> dict[str, object]:
    return _tool_body(
        request_id, RENAME_TOOL, {"action": "rename", "threadId": thread_id, "title": title}
    )


def organize_body(request_id: int, thread_id: str, action: Organize) -> dict[str, object]:
    return _tool_body(request_id, ORGANIZE_TOOL, {"action": action.value, "threadId": thread_id})


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _random_client_name() -> str:
    return f"{CLIENT_NAME_PREFIX}{token_hex(4)}"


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
        token_file: Path | None = None,
        clock: Callable[[], datetime] = _utc_now,
        client_name: Callable[[], str] = _random_client_name,
    ) -> None:
        self._server_url = server_url.rstrip("/")
        self._argv_prefix = tuple(argv_prefix)
        self._env = dict(env)
        self._timeout_seconds = timeout_seconds
        self._secrets = tuple(secrets)
        self._token_file = token_file
        self._clock = clock
        self._client_name = client_name
        self._request_ids = itertools.count(1)
        self._mcp_session: tuple[str, str] | None = None

    @classmethod
    def from_environ(
        cls,
        environ: Mapping[str, str],
        *,
        token_file: Path | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> Self:
        env = {key: environ[key] for key in CHILD_ENV_KEYS if key in environ}
        return cls(
            PROGRAM,
            env=env,
            timeout_seconds=timeout_seconds,
            secrets=secret_values(environ),
            token_file=token_file,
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
            items = _LIST_ADAPTER.validate_json(result.stdout)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        found = self._thread_on_branch(items, branch, task_number(task_id))
        logger.info(
            "t3 thread lookup",
            extra={
                "branch": branch,
                "task_id": task_id,
                "count": len(items),
                "scanned": min(len(items), FIND_THREAD_SCAN_LIMIT),
                "thread_id": found,
            },
        )
        return found

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        operation = THREAD_START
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
        result = self._run(
            operation, [*args, "--json"], stdin_text=message, context={"branch": spec.branch}
        )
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
        operation = THREAD_SEND
        result = self._run(
            operation,
            ["thread", "send", thread_id, "-", "--json"],
            stdin_text=message,
            context={"thread_id": thread_id},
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

    def rename_thread(self, thread_id: str, title: str) -> None:
        self._call_tool(
            "thread rename", thread_id, lambda request_id: rename_body(request_id, thread_id, title)
        )
        logger.info("t3 thread renamed", extra={"thread_id": thread_id, "action": "rename"})

    def organize_thread(self, thread_id: str, action: Organize) -> None:
        self._call_tool(
            f"thread {action.value}",
            thread_id,
            lambda request_id: organize_body(request_id, thread_id, action),
        )
        logger.info("t3 thread organized", extra={"thread_id": thread_id, "action": action.value})

    def metadata_failure(self) -> MetadataFailure | None:
        stored = self._read_stored()
        if stored is None or stored.mint_failed_at is None:
            return None
        return MetadataFailure(
            failed_at=stored.mint_failed_at,
            last_error=stored.last_error or "",
            attempts=stored.mint_attempts,
        )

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
        legacy = [item for item in items if title_first_word(item.title) == branch]
        for item in legacy:
            if self._is_on_branch(item, branch, unreadable):
                return item.thread_id
        checked_ids = {item.thread_id for item in (*numbered, *legacy)}
        for item in items[:FIND_THREAD_SCAN_LIMIT]:
            if item.thread_id not in checked_ids and self._is_on_branch(item, branch, unreadable):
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

    def _call_tool(
        self, operation: str, thread_id: str, build_body: Callable[[int], dict[str, object]]
    ) -> None:
        try:
            self._send_tool_call(operation, thread_id, build_body)
        except _TokenRejected:
            self._drop_token()
            try:
                self._send_tool_call(operation, thread_id, build_body)
            except _TokenRejected:
                raise AgentIDEError(operation, "T3 refused the MCP token") from None

    def _send_tool_call(
        self, operation: str, thread_id: str, build_body: Callable[[int], dict[str, object]]
    ) -> None:
        token = self._token()
        hidden = (*self._secrets, token)
        session = self._mcp_session_id(operation, token, hidden)
        body = build_body(next(self._request_ids))
        reply = self._post_mcp(operation, token, session, body, hidden)
        if reply.status == HTTP_NOT_FOUND:
            self._mcp_session = None
            session = self._mcp_session_id(operation, token, hidden)
            reply = self._post_mcp(operation, token, session, body, hidden)
        self._require_ok_status(operation, reply)
        try:
            parsed = _RpcReply.model_validate_json(reply.body)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None
        if parsed.error is not None:
            failure = parsed.error.message
        elif parsed.result is None:
            raise AgentIDEError(operation, "unexpected output shape")
        elif parsed.result.is_error:
            failure = " ".join(part.text for part in parsed.result.content)
        else:
            return
        if any(marker in failure for marker in THREAD_GONE_MARKERS):
            raise ThreadNotFound(operation, thread_id)
        raise AgentIDEError(operation, redact(failure, hidden)[:MCP_ERROR_CLIP])

    def _mcp_session_id(self, operation: str, token: str, hidden: Sequence[str]) -> str:
        if self._mcp_session is not None and self._mcp_session[0] == token:
            return self._mcp_session[1]
        reply = self._post_mcp(
            operation, token, None, initialize_body(next(self._request_ids)), hidden
        )
        self._require_ok_status(operation, reply)
        session = reply.headers.get(MCP_SESSION_HEADER)
        if not session:
            raise AgentIDEError(operation, "T3 gave no MCP session")
        self._mcp_session = (token, session)
        return session

    def _post_mcp(
        self,
        operation: str,
        token: str,
        session: str | None,
        body: dict[str, object],
        hidden: Sequence[str],
    ) -> _HttpReply:
        headers = {"Authorization": f"Bearer {token}", "Accept": MCP_ACCEPT}
        if session is not None:
            headers[MCP_SESSION_HEADER] = session
        return self._post(
            operation,
            MCP_PATH,
            json.dumps(body).encode(),
            "application/json",
            headers,
            hidden,
        )

    def _require_ok_status(self, operation: str, reply: _HttpReply) -> None:
        if reply.status == HTTP_UNAUTHORIZED:
            raise _TokenRejected
        if reply.status != HTTP_OK:
            raise AgentIDEError(operation, f"T3 replied HTTP {reply.status}")

    def _post(
        self,
        operation: str,
        path: str,
        body: bytes,
        content_type: str,
        headers: Mapping[str, str],
        hidden: Sequence[str],
    ) -> _HttpReply:
        request = Request(
            f"{self._server_url}{path}",
            data=body,
            headers={"Content-Type": content_type, **headers},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout_seconds) as response:
                return _HttpReply(
                    response.status,
                    {name.lower(): value for name, value in response.headers.items()},
                    response.read(MAX_REPLY_BYTES),
                )
        except HTTPError as error:
            try:
                return _HttpReply(
                    error.code,
                    {name.lower(): value for name, value in error.headers.items()},
                    error.read(MAX_REPLY_BYTES),
                )
            finally:
                error.close()
        except (URLError, TimeoutError, OSError, HTTPException) as error:
            detail = redact(f"{type(error).__name__}: {error}", hidden)
            raise AgentIDEUnavailable(operation, detail) from None

    def _token(self) -> str:
        if self._token_file is None:
            unconfigured = ThreadMetadataUnavailable("t3 token", "no token file configured")
            raise unconfigured
        now = self._clock()
        stored = self._read_stored()
        if (
            stored is not None
            and stored.access_token is not None
            and stored.expires_at is not None
            and now < stored.expires_at - REMINT_BEFORE
        ):
            return stored.access_token
        if (
            stored is not None
            and stored.mint_failed_at is not None
            and stored.last_attempt_at is not None
            and now - stored.last_attempt_at < MINT_RETRY_EVERY
        ):
            backing_off = ThreadMetadataUnavailable("t3 token", "mint failed, not retrying yet")
            raise backing_off
        try:
            minted = self._mint(now)
        except AgentIDEError as error:
            reason = str(error)[:MCP_ERROR_CLIP]
            self._save_stored(self._failed(stored, reason, now))
            logger.warning("t3 token mint failed", extra={"reason": reason})
            unavailable = ThreadMetadataUnavailable("t3 token", f"mint failed: {reason}")
            raise unavailable from None
        self._save_stored(
            _StoredToken(
                access_token=minted.access_token,
                expires_at=minted.expires_at,
                session_id=minted.session_id,
                client_id=minted.client_id,
                client_name=minted.client_name,
            )
        )
        if stored is not None and stored.access_token is not None:
            self._revoke(self._old_session_id(stored))
        return minted.access_token

    def _failed(self, stored: _StoredToken | None, reason: str, now: datetime) -> _StoredToken:
        base = stored or _StoredToken()
        return base.model_copy(
            update={
                "mint_failed_at": base.mint_failed_at or now,
                "last_attempt_at": now,
                "last_error": reason,
                "mint_attempts": base.mint_attempts + 1,
            }
        )

    def _mint(self, now: datetime) -> _Minted:
        name = self._client_name()
        verifier = token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        resource = f"{self._server_url}{MCP_PATH}"
        hidden = [*self._secrets, verifier]
        registered = self._post_json(
            "oauth register", REGISTER_PATH, register_body(name), _RegisterReply, hidden
        )
        pairing_code = self._pairing_code(name)
        hidden.append(pairing_code)
        decided = self._post_json(
            "oauth decision",
            DECISION_PATH,
            decision_body(
                client_id=registered.client_id,
                challenge=challenge.rstrip(b"=").decode(),
                state=token_urlsafe(16),
                resource=resource,
                pairing_code=pairing_code,
            ),
            _DecisionReply,
            hidden,
        )
        codes = parse_qs(urlsplit(decided.redirect_to).query).get("code")
        if not codes:
            missing = AgentIDEError("oauth decision", "no authorization code in the redirect")
            raise missing
        hidden.append(codes[0])
        form = token_form(
            code=codes[0], client_id=registered.client_id, verifier=verifier, resource=resource
        )
        reply = self._post(
            "oauth token",
            TOKEN_PATH,
            urlencode(form).encode(),
            "application/x-www-form-urlencoded",
            {},
            hidden,
        )
        issued = self._parsed("oauth token", reply, _TokenReply, hidden)
        return _Minted(
            access_token=issued.access_token,
            expires_at=now + timedelta(seconds=issued.expires_in),
            client_id=registered.client_id,
            session_id=self._session_id_of(name),
            client_name=name,
        )

    def _post_json[M: BaseModel](
        self,
        operation: str,
        path: str,
        payload: dict[str, object],
        model: type[M],
        hidden: Sequence[str],
    ) -> M:
        reply = self._post(
            operation, path, json.dumps(payload).encode(), "application/json", {}, hidden
        )
        return self._parsed(operation, reply, model, hidden)

    def _parsed[M: BaseModel](
        self, operation: str, reply: _HttpReply, model: type[M], hidden: Sequence[str]
    ) -> M:
        if not HTTP_OK <= reply.status < HTTP_REDIRECT:
            text = redact(reply.body.decode(errors="replace"), hidden)[:MCP_ERROR_CLIP]
            raise AgentIDEError(operation, f"T3 replied HTTP {reply.status}: {text}")
        try:
            return model.model_validate_json(reply.body)
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None

    def _pairing_code(self, name: str) -> str:
        operation = "auth pairing create"
        result = self._run(operation, ["auth", "pairing", "create", "--json", f"--label={name}"])
        if result.returncode != 0:
            raise self._failure(operation, result)
        try:
            return _PairingOutput.model_validate_json(result.stdout).credential
        except ValueError:
            raise AgentIDEError(operation, "unexpected output shape") from None

    def _session_id_of(self, name: str) -> str | None:
        operation = "auth session list"
        try:
            result = self._run(operation, ["auth", "session", "list", "--json"])
            if result.returncode != 0:
                raise self._failure(operation, result)
            sessions = _SESSION_LIST_ADAPTER.validate_json(result.stdout)
        except AgentIDEError as error:
            logger.warning("t3 token session id not found", extra={"reason": str(error)})
            return None
        except ValueError:
            logger.warning("t3 token session id not found", extra={"reason": "unexpected shape"})
            return None
        found = [session.session_id for session in sessions if session.client.label == name]
        if len(found) != 1:
            logger.warning("t3 token session id not found", extra={"matches": len(found)})
            return None
        return found[0]

    def _old_session_id(self, stored: _StoredToken) -> str | None:
        if stored.session_id is not None or stored.client_name is None:
            return stored.session_id
        found = self._session_id_of(stored.client_name)
        if found is not None:
            logger.info("t3 token old session found by label", extra={"session_id": found})
        return found

    def _revoke(self, session_id: str | None) -> None:
        if session_id is None:
            logger.warning("t3 token old session not revoked")
            return
        operation = "auth session revoke"
        try:
            result = self._run(operation, ["auth", "session", "revoke", session_id])
            if result.returncode != 0:
                raise self._failure(operation, result)
        except AgentIDEError as error:
            logger.warning(
                "t3 token old session revoke failed",
                extra={"session_id": session_id, "reason": str(error)},
            )
            return
        logger.info("t3 token old session revoked", extra={"session_id": session_id})

    def _read_stored(self) -> _StoredToken | None:
        if self._token_file is None:
            return None
        try:
            text = self._token_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as error:
            logger.warning("t3 token file unreadable", extra={"reason": type(error).__name__})
            return None
        try:
            return _StoredToken.model_validate_json(text)
        except ValueError:
            logger.warning("t3 token file unreadable", extra={"reason": "invalid content"})
            return None

    def _save_stored(self, stored: _StoredToken) -> None:
        if self._token_file is None:
            return
        pending = self._token_file.with_name(f"{self._token_file.name}.tmp")
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, TOKEN_FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(stored.model_dump_json())
        pending.replace(self._token_file)
        self._token_file.chmod(TOKEN_FILE_MODE)

    def _drop_token(self) -> None:
        self._mcp_session = None
        if self._token_file is not None:
            self._token_file.unlink(missing_ok=True)

    def _run(
        self,
        operation: str,
        args: Sequence[str],
        stdin_text: str | None = None,
        context: Mapping[str, str] | None = None,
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
            raise self._timeout_failure(operation, error, context) from None
        except ProcessError as error:
            raise AgentIDEUnavailable(operation, str(error)) from None

    def _timeout_failure(
        self, operation: str, error: ProcessTimeoutError, context: Mapping[str, str] | None
    ) -> AgentIDEError:
        if operation not in MUTATING_OPERATIONS:
            return AgentIDEUnavailable(operation, str(error))
        logger.warning("t3 call outcome unknown", extra={"result": operation, **(context or {})})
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
