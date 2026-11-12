from datetime import timedelta

import pytest
from factories import FIXED_NOW

from code_factory import lifecycle
from code_factory.models import AnsweredQuestion, JournalEntry
from code_factory.status import Status

S = Status
SINCE = FIXED_NOW
BUTTONS = ["Approve", "Reject"]


def q(*answers: str, minutes: int = 1, options: list[str] = BUTTONS) -> AnsweredQuestion:
    return AnsweredQuestion(
        options=options,
        answers={f"q{i}": a for i, a in enumerate(answers)},
        completed_at=SINCE + timedelta(minutes=minutes),
    )


CLICKS = {
    "approve": ([q("Approve")], "Approve"),
    "reject": ([q("Reject")], "Reject"),
    "nothing asked": ([], None),
    "unanswered": ([q()], None),
    "before the window": ([q("Approve", minutes=-1)], None),
    "other buttons": ([q("Yes", options=["Yes", "No"])], None),
    "latest wins": ([q("Reject", minutes=1), q("Approve", minutes=2)], "Approve"),
    "both answers in one question": ([q("Approve", "Reject")], None),
    "free text instead of a click": ([q("change the title")], None),
}


@pytest.mark.parametrize("case", list(CLICKS))
def test_clicked_gate_label(case: str) -> None:
    questions, expected = CLICKS[case]
    assert lifecycle.clicked_gate_label(questions, SINCE) == expected


def entry(minutes: int, stage: str, frm: Status, to: Status) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW + timedelta(minutes=minutes),
        from_stage=stage,
        from_status=frm,
        to_stage=stage,
        to_status=to,
        reason="r",
    )


WINDOWS = {
    "no run": ([entry(0, "discuss", S.RUNNING, S.WAITING)], None),
    "one run": ([entry(0, "discuss", S.QUEUED, S.RUNNING)], 0),
    "latest run of the stage": (
        [entry(0, "discuss", S.QUEUED, S.RUNNING), entry(5, "discuss", S.QUEUED, S.RUNNING)],
        5,
    ),
    "other stage ignored": ([entry(0, "plan", S.QUEUED, S.RUNNING)], None),
}


@pytest.mark.parametrize("case", list(WINDOWS))
def test_gate_window_start(case: str) -> None:
    journal, minutes = WINDOWS[case]
    expected = None if minutes is None else FIXED_NOW + timedelta(minutes=minutes)
    assert lifecycle.gate_window_start(journal, "discuss") == expected
