import logging
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from code_factory.models import PrState
from code_factory.ports import CodeHostError
from code_factory.process import ProcessError, ProcessResult, failure_detail, redact, run

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60.0
PROGRAM = ("gh",)
CHILD_ENV_KEYS = ("PATH", "HOME")
TOKEN_ENV = "GH_TOKEN"
PR_URL = re.compile(r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+$")
UNKNOWN_STATE_CLIP = 40


class _VendorModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)


class _PrView(_VendorModel):
    state: str
    review_decision: str | None = Field(default=None, alias="reviewDecision")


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
