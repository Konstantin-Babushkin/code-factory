from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from code_factory.models import CheckState, PrCheck

SETTLE_TIME = timedelta(minutes=5)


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
    if waited < SETTLE_TIME:
        return WaitForChecks()
    return MergeNow()
