from datetime import datetime, timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW, init_store, make_task, run_cli, seed_task
from fakes import FakeAgentIDE

from code_factory.models import AnsweredQuestion, FailureKind, JournalEntry
from code_factory.ports import AgentIDEUnavailable
from code_factory.status import Status
from code_factory.task_store import TaskStore

S = Status
THREAD = "thread-1"
RUN_START = FIXED_NOW - timedelta(minutes=10)
AFTER_GATE = FIXED_NOW + timedelta(minutes=1)
BEFORE_GATE_AFTER_REPORT = FIXED_NOW - timedelta(minutes=1)
BEFORE_RUN = RUN_START - timedelta(minutes=1)
BUTTONS = ("Approve", "Reject")


def click(
    answer: str | None, *, at: datetime = AFTER_GATE, options: tuple[str, ...] = BUTTONS
) -> AnsweredQuestion:
    answers = {} if answer is None else {"Approve the spec?": answer}
    return AnsweredQuestion(options=list(options), answers=answers, completed_at=at)


def store_waiting_at(
    tmp_path: Path, stage: str = "discuss", status: Status = S.WAITING, thread: str | None = THREAD
) -> TaskStore:
    store = init_store(tmp_path / "store")
    task = make_task(status, stage=stage).model_copy(update={"thread_id": thread})
    seed_task(store, task)
    store.save_transition(task, run_start(stage))
    return store


def run_start(stage: str) -> JournalEntry:
    return JournalEntry(
        at=RUN_START,
        from_stage=stage,
        from_status=S.QUEUED,
        to_stage=stage,
        to_status=S.RUNNING,
        reason="dispatch",
    )


def ide_with(*questions: AnsweredQuestion) -> FakeAgentIDE:
    return FakeAgentIDE(answered={THREAD: list(questions)})


def gate(
    capsys: pytest.CaptureFixture[str], store: TaskStore, ide: FakeAgentIDE, *args: str
) -> tuple[int, str, str]:
    return run_cli(capsys, "--tasks-dir", str(store.tasks_dir), "gate", "T-0001", *args, ide=ide)


def position(store: TaskStore) -> tuple[str | None, Status]:
    task = store.load_task("T-0001")
    return task.stage, task.status


def test_approve_after_an_approve_click_moves_the_task_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_waiting_at(tmp_path)

    code, out, _ = gate(capsys, store, ide_with(click("Approve")), "approve")

    assert code == 0
    assert out.strip() == "T-0001: discuss:waiting -> plan:queued"
    assert store.read_journal("T-0001")[-1].reason == "thread approve"


def test_reject_after_a_reject_click_sends_the_task_back_with_the_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_waiting_at(tmp_path, stage="plan")

    code, _, _ = gate(
        capsys, store, ide_with(click("Reject")), "reject", "--notes", "split step two"
    )

    assert code == 0
    last = store.read_journal("T-0001")[-1]
    assert (last.reason, last.failure) == ("thread reject", FailureKind.HUMAN_REJECTED)
    sent_back_to = store.load_task("T-0001").stage
    assert sent_back_to is not None
    assert "split step two" in (store.read_feedback("T-0001", sent_back_to) or "")


def test_the_latest_decision_click_wins(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = store_waiting_at(tmp_path)
    older = click("Reject", at=AFTER_GATE)
    newer = click("Approve", at=AFTER_GATE + timedelta(minutes=1))

    code, _, _ = gate(capsys, store, ide_with(older, newer), "approve")

    assert code == 0
    assert position(store) == ("plan", S.QUEUED)


def test_a_click_before_tick_reached_the_gate_still_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_waiting_at(tmp_path)

    code, _, _ = gate(
        capsys,
        store,
        ide_with(click("Reject", at=BEFORE_GATE_AFTER_REPORT)),
        "reject",
        "--notes",
        "x",
    )

    assert code == 0
    assert position(store) == ("discuss", S.QUEUED)


REFUSED_CLICKS = {
    "no question was asked": ([], "no answered"),
    "the click is older than the stage run": ([click("Approve", at=BEFORE_RUN)], "no answered"),
    "the question is still unanswered": ([click(None)], "no answered"),
    "the question had other buttons": ([click("Yes", options=("Yes", "No"))], "no answered"),
    "the human chose the other button": ([click("Reject")], "chose 'Reject'"),
}


@pytest.mark.parametrize("case", list(REFUSED_CLICKS))
def test_approve_is_refused_and_changes_nothing_unless_a_matching_click_exists(
    case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    questions, message = REFUSED_CLICKS[case]
    store = store_waiting_at(tmp_path)
    before = store.read_journal("T-0001")

    code, _, err = gate(capsys, store, ide_with(*questions), "approve")

    assert code == 1
    assert message in err
    assert position(store) == ("discuss", S.WAITING)
    assert store.read_journal("T-0001") == before


def test_reject_without_notes_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_waiting_at(tmp_path)

    code, _, err = gate(capsys, store, ide_with(click("Reject")), "reject")

    assert code == 1
    assert "non-empty --notes" in err
    assert position(store) == ("discuss", S.WAITING)


UNAVAILABLE = {
    "the task is not at a gate": (S.QUEUED, "discuss", THREAD, "not waiting at a gate"),
    "the gate is the pull request": (S.WAITING, "human_review", THREAD, "not an agent stage"),
    "the task has no thread": (S.WAITING, "discuss", None, "no thread"),
}


@pytest.mark.parametrize("case", list(UNAVAILABLE))
def test_gate_is_refused_where_a_thread_cannot_decide(
    case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, stage, thread, message = UNAVAILABLE[case]
    store = store_waiting_at(tmp_path, stage=stage, status=status, thread=thread)

    code, _, err = gate(capsys, store, ide_with(click("Approve")), "approve")

    assert code == 1
    assert message in err
    assert position(store) == (stage, status)


def test_an_unreachable_t3_server_refuses_the_gate_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_waiting_at(tmp_path)
    ide = FakeAgentIDE(error=AgentIDEUnavailable("thread transcript", "connection refused"))

    code, _, err = gate(capsys, store, ide, "approve")

    assert code == 1
    assert "connection refused" in err
    assert position(store) == ("discuss", S.WAITING)
