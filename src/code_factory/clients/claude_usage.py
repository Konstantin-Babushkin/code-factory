import json
import logging
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from code_factory.models import TokenUsage, UsageLimitHit
from code_factory.ports import UsageFormatError

PROJECTS_SUBDIR = (".claude", "projects")
_API_ERROR_FLAG = "isApiErrorMessage"
_RATE_LIMIT_ERROR = "rate_limit"
INVALID_RECORD = "invalid usage record"
NO_TIMESTAMP = "usage record without timestamp"
INVALID_LIMIT_RECORD = "invalid limit record"
NO_LIMIT_TIMESTAMP = "limit record without timestamp"

logger = logging.getLogger(__name__)


class _VendorModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class _Usage(_VendorModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_creation_input_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)


class _Message(_VendorModel):
    id: str
    model: str
    usage: _Usage | None = None


class _Line(_VendorModel):
    type: str
    cwd: str | None = None
    timestamp: AwareDatetime | None = None
    message: _Message | None = None


class _LimitLine(_VendorModel):
    type: str
    cwd: str | None = None
    timestamp: AwareDatetime | None = None


class _LimitRecord(_VendorModel):
    cwd: str | None
    hit: UsageLimitHit


class _Record(_VendorModel):
    cwd: str | None
    usage: TokenUsage


class ClaudeUsageReader:
    def __init__(self, projects_dir: Path) -> None:
        self._projects_dir = projects_dir

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        home = environ.get("HOME")
        if not home:
            raise _home_missing()
        return cls(Path(home).joinpath(*PROJECTS_SUBDIR))

    def usage_for(self, cwd: Path, since: datetime) -> list[TokenUsage]:
        return self._collect(since, cwd=str(cwd))

    def usage_since(self, since: datetime) -> list[TokenUsage]:
        return self._collect(since, cwd=None)

    def _collect(self, since: datetime, cwd: str | None) -> list[TokenUsage]:
        by_message_id: dict[str, TokenUsage] = {}
        skipped = 0
        for path in self._recent_transcripts(since):
            for line_number, text in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                try:
                    record = _parse_line(text)
                except _NotJsonError:
                    skipped += 1
                    continue
                except _BadUsageError as error:
                    logger.warning(
                        "transcript usage line skipped",
                        extra={
                            "transcript": path.name,
                            "line_number": line_number,
                            "reason": str(error),
                        },
                    )
                    continue
                if record is None:
                    continue
                if cwd is not None and record.cwd != cwd:
                    continue
                if record.usage.at < since:
                    continue
                by_message_id[record.usage.message_id] = record.usage
        if skipped:
            logger.warning("transcript lines skipped", extra={"count": skipped})
        return sorted(by_message_id.values(), key=lambda usage: usage.at)

    def limit_hits_for(self, cwd: Path, since: datetime) -> list[UsageLimitHit]:
        hits: list[UsageLimitHit] = []
        skipped = 0
        for path in self._recent_transcripts(since):
            for line_number, text in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                try:
                    record = _parse_limit_hit(text)
                except _NotJsonError:
                    skipped += 1
                    continue
                except _BadUsageError as error:
                    logger.warning(
                        "transcript limit line skipped",
                        extra={
                            "transcript": path.name,
                            "line_number": line_number,
                            "reason": str(error),
                        },
                    )
                    continue
                if record is None or record.cwd != str(cwd) or record.hit.at < since:
                    continue
                hits.append(record.hit)
        if skipped:
            logger.warning("transcript lines skipped", extra={"count": skipped})
        return sorted(hits, key=lambda hit: hit.at)

    def _recent_transcripts(self, since: datetime) -> Iterator[Path]:
        if not self._projects_dir.is_dir():
            return
        threshold = since.timestamp()
        for path in sorted(self._projects_dir.rglob("*.jsonl")):
            if path.stat().st_mtime >= threshold:
                yield path


def _home_missing() -> UsageFormatError:
    return UsageFormatError("HOME is not set")


class _NotJsonError(Exception):
    pass


class _BadUsageError(Exception):
    pass


def _parse_line(text: str) -> _Record | None:
    if not text.strip():
        return None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        raise _NotJsonError from None
    if not isinstance(raw, dict) or raw.get("type") != "assistant":
        return None
    message = raw.get("message")
    if not isinstance(message, dict) or message.get("usage") is None:
        return None
    try:
        line = _Line.model_validate(raw)
    except ValidationError:
        raise _BadUsageError(INVALID_RECORD) from None
    if line.message is None or line.message.usage is None or line.timestamp is None:
        raise _BadUsageError(NO_TIMESTAMP) from None
    usage = line.message.usage
    # Claude Code writes zero-usage assistant records (model "<synthetic>") for turns that never
    # reached a model; they cost nothing and have no price.
    if (
        usage.input_tokens
        + usage.output_tokens
        + usage.cache_creation_input_tokens
        + usage.cache_read_input_tokens
        == 0
    ):
        return None
    return _Record(
        cwd=line.cwd,
        usage=TokenUsage(
            message_id=line.message.id,
            model=line.message.model,
            at=line.timestamp,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_write_tokens=usage.cache_creation_input_tokens,
            cache_read_tokens=usage.cache_read_input_tokens,
        ),
    )


def _parse_limit_hit(text: str) -> _LimitRecord | None:
    if not text.strip():
        return None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        raise _NotJsonError from None
    if (
        not isinstance(raw, dict)
        or raw.get("type") != "assistant"
        or raw.get(_API_ERROR_FLAG) is not True
        or raw.get("error") != _RATE_LIMIT_ERROR
    ):
        return None
    try:
        line = _LimitLine.model_validate(raw)
    except ValidationError:
        raise _BadUsageError(INVALID_LIMIT_RECORD) from None
    if line.timestamp is None:
        raise _BadUsageError(NO_LIMIT_TIMESTAMP)
    return _LimitRecord(cwd=line.cwd, hit=UsageLimitHit(at=line.timestamp))
