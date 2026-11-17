import logging
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from code_factory.models import CheckState, PrCheck, PrRef, PrState
from code_factory.ports import CodeHostError, PrAlreadyExists
from code_factory.process import (
    ProcessError,
    ProcessResult,
    failure_detail,
    redact,
    run,
    secret_values,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0
PROGRAM = ("gh",)
CHILD_ENV_KEYS = ("PATH", "HOME")
TOKEN_ENV = "GH_TOKEN"
PR_URL_PATTERN = r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+"
PR_URL = re.compile(rf"^{PR_URL_PATTERN}$")
PR_URL_IN_TEXT = re.compile(PR_URL_PATTERN)
ALREADY_EXISTS_MARKER = "already exists"
NO_CHECKS_MARKER = "no checks reported"
CHECKS_PENDING_EXIT_CODE = 8
CHECKS_JSON_EXIT_CODES = (0, 1, CHECKS_PENDING_EXIT_CODE)
UNKNOWN_STATE_CLIP = 40
CHECK_STATES = {
    "pass": CheckState.PASSED,
    "skipping": CheckState.SKIPPED,
    "fail": CheckState.FAILED,
    "cancel": CheckState.FAILED,
    "pending": CheckState.PENDING,
}


class _VendorModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)


class _PrView(_VendorModel):
    state: str
    review_decision: str | None = Field(default=None, alias="reviewDecision")


class _PrDraftView(_VendorModel):
    is_draft: bool = Field(alias="isDraft")


class _PrListItem(_VendorModel):
    url: str


_LIST_ADAPTER = TypeAdapter(list[_PrListItem])


class _CheckRow(_VendorModel):
    name: str
    bucket: str


_CHECKS_ADAPTER = TypeAdapter(list[_CheckRow])


def _pr_state(state: str, review_decision: str | None) -> PrState | None:
    if state == "OPEN" and review_decision == "CHANGES_REQUESTED":
        return PrState.CHANGES_REQUESTED
    if state == "OPEN":
        return PrState.OPEN
    if state == "MERGED":
        return PrState.MERGED
    if state == "CLOSED":
        return PrState.CLOSED
    return None


class GitHubClient:
    def __init__(
        self,
        argv_prefix: Sequence[str],
        *,
        checkout: Path,
        env: Mapping[str, str],
        timeout_seconds: float,
        secrets: Sequence[str] = (),
    ) -> None:
        self._argv_prefix = tuple(argv_prefix)
        self._checkout = checkout
        self._env = dict(env)
        self._timeout_seconds = timeout_seconds
        self._secrets = tuple(secrets)

    @classmethod
    def from_environ(
        cls,
        environ: Mapping[str, str],
        *,
        checkout: Path,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> Self:
        env = {key: environ[key] for key in CHILD_ENV_KEYS if key in environ}
        if environ.get(TOKEN_ENV):
            env[TOKEN_ENV] = environ[TOKEN_ENV]
        return cls(
            PROGRAM,
            checkout=checkout,
            env=env,
            timeout_seconds=timeout_seconds,
            secrets=secret_values(environ),
        )

    def create_draft_pr(self, *, base: str, head: str, title: str, body: str) -> PrRef:
        operation = "pr create"
        args = [
            "pr",
            "create",
            "--draft",
            f"--base={base}",
            f"--head={head}",
            f"--title={title}",
            "--body-file=-",
        ]
        result = self._run(operation, args, stdin_text=body)
        if result.returncode != 0:
            if ALREADY_EXISTS_MARKER in result.stderr:
                existing = PR_URL_IN_TEXT.search(result.stderr)
                url = existing.group() if existing else None
                logger.info(
                    "draft pull request already exists",
                    extra={"branch": head, "pr_url": url},
                )
                raise PrAlreadyExists(head, url)
            error = self._failure(operation, result)
            raise error
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if not lines or PR_URL.fullmatch(lines[-1]) is None:
            raise CodeHostError(operation, "no pull request URL in gh output")
        logger.info("draft pull request created", extra={"pr_url": lines[-1], "branch": head})
        return PrRef(url=lines[-1])

    def find_pr(self, head: str) -> PrRef | None:
        operation = "pr list"
        result = self._run(operation, ["pr", "list", f"--head={head}", "--state=all", "--json=url"])
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        try:
            items = _LIST_ADAPTER.validate_json(result.stdout)
        except ValueError:
            raise CodeHostError(operation, "unexpected output shape") from None
        if any(PR_URL.fullmatch(item.url) is None for item in items):
            raise CodeHostError(operation, "not a pull request URL in gh output")
        logger.info("pull request lookup", extra={"branch": head, "count": len(items)})
        return PrRef(url=items[0].url) if items else None

    def pr_state(self, pr_url: str) -> PrState:
        operation = "pr view"
        if PR_URL.fullmatch(pr_url) is None:
            raise CodeHostError(operation, "not a pull request URL")
        result = self._run(operation, ["pr", "view", pr_url, "--json=state,reviewDecision"])
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        try:
            view = _PrView.model_validate_json(result.stdout)
        except ValueError:
            raise CodeHostError(operation, "unexpected output shape") from None
        state = _pr_state(view.state, view.review_decision)
        if state is None:
            clipped = redact(view.state, self._secrets)[:UNKNOWN_STATE_CLIP]
            raise CodeHostError(operation, f"unknown pull request state {clipped}")
        return state

    def update_pr_body(self, pr_url: str, body: str) -> None:
        operation = "pr edit"
        if PR_URL.fullmatch(pr_url) is None:
            raise CodeHostError(operation, "not a pull request URL")
        result = self._run(operation, ["pr", "edit", pr_url, "--body-file=-"], stdin_text=body)
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        logger.info("pull request body updated", extra={"pr_url": pr_url})

    def pr_checks(self, pr_url: str) -> list[PrCheck]:
        operation = "pr checks"
        if PR_URL.fullmatch(pr_url) is None:
            raise CodeHostError(operation, "not a pull request URL")
        result = self._run(operation, ["pr", "checks", pr_url, "--json=name,bucket"])
        has_json = bool(result.stdout.strip())
        if result.returncode == 1 and not has_json and NO_CHECKS_MARKER in result.stderr:
            logger.info("pull request has no checks", extra={"pr_url": pr_url})
            return []
        if result.returncode not in CHECKS_JSON_EXIT_CODES or (
            result.returncode == 1 and not has_json
        ):
            error = self._failure(operation, result)
            raise error
        try:
            rows = _CHECKS_ADAPTER.validate_json(result.stdout)
        except ValueError:
            raise CodeHostError(operation, "unexpected output shape") from None
        checks: list[PrCheck] = []
        for row in rows:
            state = CHECK_STATES.get(row.bucket)
            if state is None:
                clipped = redact(row.bucket, self._secrets)[:UNKNOWN_STATE_CLIP]
                raise CodeHostError(operation, f"unknown check bucket {clipped}")
            checks.append(PrCheck(name=row.name, state=state))
        logger.info("pull request checks read", extra={"pr_url": pr_url, "count": len(checks)})
        return checks

    def mark_ready(self, pr_url: str) -> None:
        view_operation = "pr view"
        if PR_URL.fullmatch(pr_url) is None:
            raise CodeHostError(view_operation, "not a pull request URL")
        viewed = self._run(view_operation, ["pr", "view", pr_url, "--json=isDraft"])
        if viewed.returncode != 0:
            error = self._failure(view_operation, viewed)
            raise error
        try:
            is_draft = _PrDraftView.model_validate_json(viewed.stdout).is_draft
        except ValueError:
            raise CodeHostError(view_operation, "unexpected output shape") from None
        if not is_draft:
            return
        ready_operation = "pr ready"
        readied = self._run(ready_operation, ["pr", "ready", pr_url])
        if readied.returncode != 0:
            error = self._failure(ready_operation, readied)
            raise error
        logger.info("pull request marked ready", extra={"pr_url": pr_url})

    def merge_pr(self, pr_url: str) -> None:
        operation = "pr merge"
        if PR_URL.fullmatch(pr_url) is None:
            raise CodeHostError(operation, "not a pull request URL")
        result = self._run(operation, ["pr", "merge", pr_url, "--squash"])
        if result.returncode != 0:
            error = self._failure(operation, result)
            raise error
        logger.info("pull request merged", extra={"pr_url": pr_url})

    def _run(
        self, operation: str, args: Sequence[str], stdin_text: str | None = None
    ) -> ProcessResult:
        try:
            return run(
                [*self._argv_prefix, *args],
                cwd=self._checkout,
                env=self._env,
                timeout=self._timeout_seconds,
                stdin_text=stdin_text,
            )
        except ProcessError as error:
            raise CodeHostError(operation, str(error)) from None

    def _failure(self, operation: str, result: ProcessResult) -> CodeHostError:
        return CodeHostError(operation, failure_detail(result, self._secrets))
