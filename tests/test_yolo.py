from datetime import timedelta

import pytest
from factories import FIXED_NOW
from journals import created, dispatch, end, line

from code_factory.models import CheckState, JournalEntry, PrCheck
from code_factory.status import Status
from code_factory.yolo import (
    NO_CHECKS_GRACE,
    FailChecks,
    MergeDecision,
    MergeNow,
    WaitForChecks,
    decide_merge,
    waiting_since,
)

PASSED = CheckState.PASSED
FAILED = CheckState.FAILED
PENDING = CheckState.PENDING


def checks(*states: tuple[str, CheckState]) -> list[PrCheck]:
    return [PrCheck(name=name, state=state) for name, state in states]


@pytest.mark.parametrize(
    ("reported", "waited", "expected"),
    [
        pytest.param(
            checks(("lint", PASSED), ("test", PASSED)),
            timedelta(0),
            MergeNow(),
            id="all passed merges",
        ),
        pytest.param(
            checks(("lint", PASSED), ("optional", PASSED)),
            timedelta(0),
            MergeNow(),
            id="skipped counts as passed and merges",
        ),
        pytest.param(
            checks(("lint", FAILED), ("test", PENDING), ("build", FAILED), ("docs", PASSED)),
            timedelta(0),
            FailChecks(names=("lint", "build")),
            id="one failed and one pending fails naming only the failed",
        ),
        pytest.param(
            checks(("lint", PASSED), ("test", PENDING)),
            timedelta(hours=1),
            WaitForChecks(),
            id="pending waits however long it has waited",
        ),
        pytest.param(
            [],
            timedelta(minutes=4),
            WaitForChecks(),
            id="no checks within the grace waits",
        ),
        pytest.param(
            [],
            NO_CHECKS_GRACE,
            MergeNow(),
            id="no checks after exactly the grace merges",
        ),
    ],
)
def test_decide_merge(reported: list[PrCheck], waited: timedelta, expected: MergeDecision) -> None:
    assert decide_merge(reported, waited) == expected


def test_no_checks_grace_is_five_minutes() -> None:
    assert timedelta(minutes=5) == NO_CHECKS_GRACE


def waiting_journal() -> list[JournalEntry]:
    return [
        created(0, "discuss"),
        dispatch(1, "human_review", "human_review:1"),
        end(2, "human_review", "human_review:1", "human_review", Status.WAITING),
        line(3, "human_review", Status.WAITING, "implement", Status.QUEUED, reason="reject"),
        dispatch(4, "human_review", "human_review:2"),
        end(5, "human_review", "human_review:2", "human_review", Status.WAITING),
        line(6, "human_review", Status.WAITING, "human_review", Status.WAITING, reason="pr"),
    ]


def test_waiting_since_is_the_last_time_the_stage_started_waiting() -> None:
    since = waiting_since(waiting_journal(), "human_review")

    assert since == FIXED_NOW + timedelta(minutes=6)


def test_waiting_since_is_none_when_the_stage_never_waited() -> None:
    assert waiting_since(waiting_journal(), "ai_review") is None
