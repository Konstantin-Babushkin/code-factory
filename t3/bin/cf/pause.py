from datetime import datetime, timedelta

from cf.errors import UsageError
from cf.jsonvalue import Json

MAX_PAUSE_MINUTES = 525600


def parse_pause_minutes(text: str) -> int:
    try:
        minutes = int(text)
    except ValueError as error:
        raise UsageError from error
    if not 1 <= minutes <= MAX_PAUSE_MINUTES:
        raise UsageError
    return minutes


def pause_until(now: datetime, minutes: int) -> str:
    return (now + timedelta(minutes=minutes)).isoformat()


def pause_value(until: str, reason_words: list[str]) -> Json:
    return {"until": until, "reason": " ".join(reason_words) or "manual"}
