from datetime import datetime, timedelta

from cf.jsonvalue import Json


def pause_until(now: datetime, minutes: int) -> str:
    return (now + timedelta(minutes=minutes)).isoformat()


def pause_value(until: str, reason_words: list[str]) -> Json:
    return {"until": until, "reason": " ".join(reason_words) or "manual"}
