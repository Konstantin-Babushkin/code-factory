import html
import json
import logging
import re
from collections.abc import Mapping
from http.client import HTTPException
from typing import Self
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict

from code_factory.ports import NotifierError
from code_factory.process import redact

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
DEFAULT_TIMEOUT_SECONDS = 10.0
NO_DESCRIPTION = "no description"
MISSING_TOKEN = f"{TOKEN_ENV} is not set"
REQUEST_FAILED = "telegram request failed"
# Telegram links a bare `spec.md` (.md is a country domain); a code span is never linked.
FILE_OR_URL = re.compile(r"(https?://\S+)|([\w./-]*\w\.[A-Za-z]\w*)")


def _code_file_names(text: str) -> str:
    def mark(match: re.Match[str]) -> str:
        return match.group(0) if match.group(1) else f"<code>{match.group(2)}</code>"

    return FILE_OR_URL.sub(mark, html.escape(text, quote=False))


def to_telegram_html(text: str) -> str:
    subject, separator, rest = text.partition("\n")
    head = _code_file_names(subject)
    if "<code>" not in head:
        head = f"<b>{head}</b>"
    return head + separator + _code_file_names(rest)


class _Reply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    ok: bool
    description: str | None = None


class TelegramClient:
    def __init__(
        self,
        *,
        token: str,
        destination: str,
        timeout_seconds: float,
        base_url: str = TELEGRAM_API,
    ) -> None:
        self._token = token
        self._destination = destination
        self._timeout_seconds = timeout_seconds
        self._base_url = base_url

    @classmethod
    def from_environ(
        cls,
        environ: Mapping[str, str],
        *,
        destination: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        base_url: str = TELEGRAM_API,
    ) -> Self:
        token = environ.get(TOKEN_ENV, "").strip()
        if not token:
            raise NotifierError(MISSING_TOKEN)
        return cls(
            token=token,
            destination=destination,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
        )

    def send(self, text: str) -> None:
        failure: NotifierError | None = None
        try:
            request = Request(
                f"{self._base_url}/bot{self._token}/sendMessage",
                data=json.dumps(
                    {
                        "chat_id": self._destination,
                        "text": to_telegram_html(text),
                        "parse_mode": "HTML",
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=self._timeout_seconds) as response:
                status: int = response.status
                body: bytes = response.read()
        except HTTPError as error:
            failure = self._http_failure(error)
        except TimeoutError:
            failure = self._failure(f"telegram timed out after {self._timeout_seconds}s")
        except URLError as error:
            failure = self._failure(self._unreachable_detail(error.reason))
        except (OSError, HTTPException, ValueError) as error:
            # these carry the URL with the token repr-escaped, which redact cannot match
            failure = self._failure(
                f"{REQUEST_FAILED}: {type(error).__name__}", error_type=type(error).__name__
            )
        else:
            failure = self._reply_failure(body, status)
            if failure is None:
                logger.info("telegram message sent", extra={"http_status": status})
        # raised outside the handlers: inside one, __context__ would keep the token-bearing error
        if failure is not None:
            raise failure

    def _reply_failure(self, body: bytes, status: int) -> NotifierError | None:
        try:
            reply = _Reply.model_validate_json(body)
        except ValueError:
            return self._failure("unexpected reply from telegram", status)
        if reply.ok:
            return None
        detail = f"telegram rejected the message: {reply.description or NO_DESCRIPTION}"
        return self._failure(detail, status)

    def _unreachable_detail(self, reason: object) -> str:
        if isinstance(reason, TimeoutError):
            return f"telegram timed out after {self._timeout_seconds}s"
        return f"telegram unreachable: {reason}"

    def _http_failure(self, error: HTTPError) -> NotifierError:
        try:
            description = _Reply.model_validate_json(error.read()).description
        except OSError, HTTPException, ValueError:
            description = None
        finally:
            error.close()
        return self._failure(
            f"telegram replied HTTP {error.code}: {description or NO_DESCRIPTION}", error.code
        )

    def _failure(
        self, detail: str, http_status: int | None = None, error_type: str | None = None
    ) -> NotifierError:
        failure = NotifierError(redact(detail, [self._token]))
        extra: dict[str, int | str] = {}
        if http_status is not None:
            extra["http_status"] = http_status
        if error_type is not None:
            extra["error_type"] = error_type
        logger.warning("telegram send failed", extra=extra)
        return failure
