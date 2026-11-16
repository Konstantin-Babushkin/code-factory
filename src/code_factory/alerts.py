import fcntl
import logging
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import AwareDatetime, Field, ValidationError

from code_factory.fsutil import write_text_atomic
from code_factory.models import AlertsConfig, FrozenModel
from code_factory.ports import Notifier, NotifierError
from code_factory.redaction import redact

logger = logging.getLogger(__name__)

ALERTS_LEDGER_FILE = "alerts.jsonl"
SAVED_ALERTS_FILE = "alerts_destination.json"
MAX_DETAIL_CHARS = 300
MAX_SUBJECT_CHARS = 200
MAX_ERROR_CHARS = 300
ELLIPSIS = "…"


@dataclass(frozen=True)
class Alert:
    key: str
    subject: str
    evidence: str
    task_id: str | None = None
    stage: str | None = None
    status: str | None = None


@dataclass(frozen=True)
class NoNotifier:
    reason: str


class LedgerRecord(FrozenModel):
    key: str
    at: AwareDatetime
    is_sent: bool
    attempt: int = Field(ge=1)
    error: str | None = None


@dataclass(frozen=True)
class LedgerState:
    is_sent: bool
    failures: int
    last_error: str | None


@dataclass(frozen=True)
class DeliveryReport:
    sent: int = 0
    already_sent: int = 0
    failed: int = 0
    abandoned: int = 0
    undeliverable: int = 0


def clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + ELLIPSIS


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _clipped_logged(text: str, limit: int, alert_key: str) -> str:
    clipped = clip(text, limit)
    if clipped != text:
        logger.info(
            "alert truncated",
            extra={"alert_key": alert_key, "original_chars": len(text), "kept_chars": len(clipped)},
        )
    return clipped


def _redacted(alert: Alert, secrets: Sequence[str]) -> tuple[str, str]:
    subject = redact(alert.subject, secrets)
    evidence = redact(alert.evidence, secrets)
    if subject != alert.subject or evidence != alert.evidence:
        logger.info("alert redacted", extra={"alert_key": alert.key})
    return subject, evidence


def render_alert(alert: Alert, secrets: Sequence[str]) -> str:
    redacted_subject, redacted_evidence = _redacted(alert, secrets)
    subject = _clipped_logged(_one_line(redacted_subject), MAX_SUBJECT_CHARS, alert.key)
    evidence = _clipped_logged(_one_line(redacted_evidence), MAX_DETAIL_CHARS, alert.key)
    position = " ".join(part for part in (alert.stage, alert.status) if part is not None)
    detail = f"{position}: {evidence}" if position else evidence
    return f"{subject}\n{detail}"


def _fold(states: dict[str, LedgerState], record: LedgerRecord) -> None:
    previous = states.get(record.key, LedgerState(is_sent=False, failures=0, last_error=None))
    if record.is_sent:
        states[record.key] = LedgerState(True, previous.failures, previous.last_error)
    else:
        states[record.key] = LedgerState(previous.is_sent, previous.failures + 1, record.error)


class AlertLedger:
    def __init__(self, path: Path) -> None:
        self._path = path

    def states(self) -> dict[str, LedgerState]:
        states: dict[str, LedgerState] = {}
        if not self._path.exists():
            return states
        text = self._path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            try:
                record = LedgerRecord.model_validate_json(line)
            except ValidationError:
                logger.warning("alert ledger line skipped", extra={"line": number})
                continue
            _fold(states, record)
        return states

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        with self._path.open("a", encoding="utf-8") as lock_handle:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_handle, fcntl.LOCK_UN)

    def record(self, record: LedgerRecord) -> None:
        is_new = not self._path.exists() or self._path.stat().st_size == 0
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(record.model_dump_json() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if is_new:
            directory_fd = os.open(self._path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)


class SavedAlerts:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> AlertsConfig | None:
        try:
            return AlertsConfig.model_validate_json(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError, ValidationError) as error:
            logger.warning("saved alerts destination unreadable", extra={"reason": str(error)})
            return None

    def save(self, alerts: AlertsConfig) -> bool:
        text = alerts.model_dump_json()
        try:
            if self._path.read_bytes() == text.encode("utf-8"):
                return False
        except FileNotFoundError:
            pass
        write_text_atomic(self._path, text)
        return True

    def clear(self) -> bool:
        try:
            self._path.unlink()
        except FileNotFoundError:
            return False
        return True


def _report_undeliverable(alerts: list[Alert], reason: str, ledger: AlertLedger) -> DeliveryReport:
    states = ledger.states()
    already_sent = undeliverable = 0
    for alert in alerts:
        if alert.key in states and states[alert.key].is_sent:
            already_sent += 1
            continue
        logger.error("%s", reason, extra={"alert_key": alert.key})
        undeliverable += 1
    return DeliveryReport(already_sent=already_sent, undeliverable=undeliverable)


def _failure_record(alert: Alert, now: datetime, attempt: int, detail: str) -> LedgerRecord:
    return LedgerRecord(
        key=alert.key,
        at=now,
        is_sent=False,
        attempt=attempt,
        error=detail[:MAX_ERROR_CHARS],
    )


def deliver(
    alerts: list[Alert],
    channel: Notifier | NoNotifier,
    ledger: AlertLedger,
    now: datetime,
    max_attempts: int,
    *,
    secrets: Sequence[str],
) -> DeliveryReport:
    if isinstance(channel, NoNotifier):
        return _report_undeliverable(alerts, channel.reason, ledger)
    if not alerts:
        return DeliveryReport()
    with ledger.exclusive():
        return _deliver_locked(alerts, channel, ledger, now, max_attempts, secrets)


def _deliver_locked(
    alerts: list[Alert],
    channel: Notifier,
    ledger: AlertLedger,
    now: datetime,
    max_attempts: int,
    secrets: Sequence[str],
) -> DeliveryReport:
    states = ledger.states()
    sent = already_sent = failed = abandoned = 0
    for alert in alerts:
        state = states.get(alert.key, LedgerState(is_sent=False, failures=0, last_error=None))
        if state.is_sent:
            logger.debug("alert already sent", extra={"alert_key": alert.key})
            already_sent += 1
            continue
        if state.failures >= max_attempts:
            logger.debug("alert abandoned earlier", extra={"alert_key": alert.key})
            abandoned += 1
            continue
        attempt = state.failures + 1
        try:
            channel.send(render_alert(alert, secrets))
        except NotifierError as error:
            record = _failure_record(alert, now, attempt, error.detail)
            ledger.record(record)
            _fold(states, record)
            logger.warning("alert send failed", extra={"alert_key": alert.key, "attempt": attempt})
            if attempt >= max_attempts:
                logger.exception(
                    "alert delivery abandoned",
                    extra={"alert_key": alert.key, "attempt": attempt, "reason": record.error},
                )
            failed += 1
            continue
        record = LedgerRecord(key=alert.key, at=now, is_sent=True, attempt=attempt)
        ledger.record(record)
        _fold(states, record)
        sent += 1
    return DeliveryReport(sent, already_sent, failed, abandoned, 0)
