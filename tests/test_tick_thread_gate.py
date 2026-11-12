import logging
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW
from tick_harness import TASK_ID, THREAD, Rig, rig_for

from code_factory.models import AnsweredQuestion, JournalEntry, Task
from code_factory.ports import AgentIDEUnavailable
from code_factory.status import Status

RUN_START = FIXED_NOW - timedelta(minutes=10)
BUTTONS = ["Approve", "Reject"]


def click(answer: str, at: datetime = RUN_START + timedelta(minutes=5)) -> AnsweredQuestion:
    return AnsweredQuestion(options=BUTTONS, answers={"Approve discuss?": answer}, completed_at=at)


def waiting_at_discuss(rig: Rig, *questions: AnsweredQuestion) -> Task:
    task = rig.seed("discuss", status=Status.WAITING)
    rig.store.save_transition(
        task,
        JournalEntry(
            at=RUN_START,
            from_stage="discuss",
            from_status=Status.QUEUED,
            to_stage="discuss",
            to_status=Status.RUNNING,
            reason="dispatch",
        ),
    )
    rig.ide.answered[THREAD] = list(questions)
    return task


def reasons(rig: Rig) -> list[str]:
    return [entry.reason for entry in rig.store.read_journal(TASK_ID)]


def test_an_approve_click_moves_the_task_past_the_gate(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_discuss(rig, click("Approve"))

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert rig.task().stage == "plan"
    assert "thread approve" in reasons(rig)
    assert any(r.message == "gate approved from thread" for r in caplog.records)


NO_APPROVE = {
    "no click": [],
    "a reject click is left to the agent": [click("Reject")],
    "a click older than the stage run": [click("Approve", at=RUN_START - timedelta(seconds=1))],
}


@pytest.mark.parametrize("case", list(NO_APPROVE))
def test_the_task_stays_at_the_gate_without_an_approve_click(case: str, tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_discuss(rig, *NO_APPROVE[case])

    rig.tick()

    assert (rig.task().stage, rig.task().status) == ("discuss", Status.WAITING)
    assert "thread approve" not in reasons(rig)


def test_an_unreachable_t3_leaves_the_gate_alone_and_logs_why(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_discuss(rig, click("Approve"))
    rig.ide.error = AgentIDEUnavailable("thread transcript", "server down")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert (rig.task().stage, rig.task().status) == ("discuss", Status.WAITING)
    assert any(r.message == "thread gate unavailable" for r in caplog.records)


def test_a_second_tick_after_approval_does_not_approve_again(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_discuss(rig, click("Approve"))

    rig.tick()
    rig.tick()

    assert reasons(rig).count("thread approve") == 1
