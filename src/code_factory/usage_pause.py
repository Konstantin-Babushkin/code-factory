import logging
from datetime import datetime, timedelta
from typing import Protocol

from code_factory.health import pause_until
from code_factory.models import UsagePause
from code_factory.task_store import UsagePauseUnreadableError

logger = logging.getLogger(__name__)


class PauseStore(Protocol):
    def read_usage_pause(self) -> UsagePause | None: ...


def active_pause_until(store: PauseStore, minutes: int, now: datetime) -> datetime | None:
    try:
        return pause_until(store.read_usage_pause(), now)
    except UsagePauseUnreadableError as error:
        logger.exception(
            "usage pause unreadable", extra={"path": str(error.path), "reason": error.detail}
        )
        end = error.modified_at + timedelta(minutes=minutes)
        return end if now < end else None
