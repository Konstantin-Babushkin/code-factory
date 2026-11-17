from datetime import timedelta

import pytest

from code_factory.models import CheckState, PrCheck
from code_factory.yolo import (
    SETTLE_TIME,
    FailChecks,
    MergeDecision,
    MergeNow,
    WaitForChecks,
    decide_merge,
)

PASSED = CheckState.PASSED
FAILED = CheckState.FAILED
PENDING = CheckState.PENDING
SKIPPED = CheckState.SKIPPED
JUST_BEFORE_SETTLE = SETTLE_TIME - timedelta(seconds=1)


def checks(*states: tuple[str, CheckState]) -> list[PrCheck]:
    return [PrCheck(name=name, state=state) for name, state in states]


@pytest.mark.parametrize(
    ("reported", "waited", "expected"),
    [
        pytest.param(
            checks(("lint", FAILED), ("test", PENDING), ("build", FAILED), ("docs", PASSED)),
            timedelta(0),
            FailChecks(names=("lint", "build")),
            id="failed beats pending and names only the failed",
        ),
        pytest.param(
            checks(("lint", FAILED), ("test", PASSED)),
            timedelta(hours=1),
            FailChecks(names=("lint",)),
            id="failed fails after the settle too",
        ),
        pytest.param(
            checks(("lint", PASSED), ("test", PENDING)),
            timedelta(hours=1),
            WaitForChecks(),
            id="pending waits even after the settle",
        ),
        pytest.param(
            checks(("lint", PASSED), ("test", PASSED)),
            JUST_BEFORE_SETTLE,
            WaitForChecks(),
            id="all passed before the settle waits",
        ),
        pytest.param(
            checks(("lint", PASSED), ("test", PASSED)),
            SETTLE_TIME,
            MergeNow(),
            id="all passed exactly at the settle merges",
        ),
        pytest.param(
            checks(("lint", PASSED), ("optional", SKIPPED)),
            SETTLE_TIME,
            MergeNow(),
            id="skipped and passed after the settle merges",
        ),
        pytest.param(
            checks(("optional", SKIPPED)),
            JUST_BEFORE_SETTLE,
            WaitForChecks(),
            id="only skipped before the settle waits",
        ),
        pytest.param(
            checks(("optional", SKIPPED)),
            SETTLE_TIME,
            MergeNow(),
            id="only skipped after the settle merges",
        ),
        pytest.param(
            [],
            JUST_BEFORE_SETTLE,
            WaitForChecks(),
            id="empty before the settle waits",
        ),
        pytest.param(
            [],
            SETTLE_TIME,
            MergeNow(),
            id="empty after the settle merges",
        ),
        pytest.param(
            checks(("lint", PASSED)),
            -timedelta(seconds=1),
            WaitForChecks(),
            id="negative waited waits",
        ),
    ],
)
def test_decide_merge(reported: list[PrCheck], waited: timedelta, expected: MergeDecision) -> None:
    assert decide_merge(reported, waited) == expected


def test_settle_time_is_five_minutes() -> None:
    assert timedelta(minutes=5) == SETTLE_TIME
