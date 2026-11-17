from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from code_factory.models import CheckState, JournalEntry, PrCheck
from code_factory.status import Status

NO_CHECKS_GRACE = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class MergeNow:
    pass


@dataclass(frozen=True, slots=True)
class WaitForChecks:
    pass


@dataclass(frozen=True, slots=True)
class FailChecks:
    names: tuple[str, ...]


type MergeDecision = MergeNow | WaitForChecks | FailChecks


def decide_merge(checks: Sequence[PrCheck], waited: timedelta) -> MergeDecision:
    failed = tuple(check.name for check in checks if check.state is CheckState.FAILED)
    if failed:
        return FailChecks(names=failed)
    if any(check.state is CheckState.PENDING for check in checks):
        return WaitForChecks()
    if not checks and waited < NO_CHECKS_GRACE:
        return WaitForChecks()
    return MergeNow()


def waiting_since(journal: Sequence[JournalEntry], stage: str) -> datetime | None:
    starts = [
        entry.at
        for entry in journal
        if entry.to_stage == stage and entry.to_status is Status.WAITING
    ]
    return starts[-1] if starts else None
