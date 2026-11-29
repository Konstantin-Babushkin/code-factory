from dataclasses import dataclass
from datetime import datetime

from cf.jsonvalue import Json, ShapeError, optional_str
from cf.model import StoreEntry

HOLD_PREFIX = "cf/hold/"


@dataclass(frozen=True, slots=True)
class Hold:
    repo: str
    since: str | None
    reason: str | None
    pr: str | None
    revert_pr: str | None


def hold_key(repo: str) -> str:
    return f"{HOLD_PREFIX}{repo}"


def hold_value(now: datetime, reason: str) -> Json:
    since = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"since": since, "reason": reason, "pr": None, "revertPr": None, "runId": None}


def parse_holds(entries: list[StoreEntry]) -> list[Hold]:
    holds: list[Hold] = []
    for entry in entries:
        if not isinstance(entry.value, dict):
            raise ShapeError(f"hold {entry.key} is not an object")
        value = entry.value
        holds.append(
            Hold(
                repo=entry.key.removeprefix(HOLD_PREFIX),
                since=optional_str(value, "since"),
                reason=optional_str(value, "reason"),
                pr=optional_str(value, "pr"),
                revert_pr=optional_str(value, "revertPr"),
            )
        )
    return holds


def format_hold_line(hold: Hold) -> str:
    line = f"  {hold.repo}  since {hold.since}  {hold.reason}"
    if hold.pr is not None:
        line += f"  pr={hold.pr}"
    if hold.revert_pr is not None:
        line += f"  revert={hold.revert_pr}"
    return line


def hold_banner(repo: str, reason: str) -> str:
    return f"{repo} on hold: {reason}"
