from datetime import datetime, timedelta

from cf.errors import UsageError
from cf.jsonvalue import Json, ShapeError, optional_str
from cf.model import StoreEntry

PAUSE_KEY = "cf/pause"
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


def parse_pause_until(text: str | None) -> datetime:
    if text is None:
        raise ShapeError("pause has no until")
    try:
        until = datetime.fromisoformat(text)
    except ValueError as error:
        raise ShapeError(f"pause until {text!r} is not an ISO datetime") from error
    if until.tzinfo is None:
        raise ShapeError(f"pause until {text!r} has no timezone")
    return until


def format_pause_line(entries: list[StoreEntry], now: datetime) -> str:
    for entry in entries:
        if entry.key != PAUSE_KEY:
            continue
        if not isinstance(entry.value, dict):
            raise ShapeError(f"pause {entry.key} is not an object")
        until = optional_str(entry.value, "until")
        reason = optional_str(entry.value, "reason")
        label = "pause expired" if parse_pause_until(until) <= now else "paused until"
        return f"{label} {until}  {reason}"
    return "not paused"
