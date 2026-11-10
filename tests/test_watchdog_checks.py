from datetime import timedelta

import pytest
from factories import FIXED_NOW, make_task, resume_for

from code_factory.models import FactoryConfig, JournalEntry, Pipeline, TargetConfig, Task
from code_factory.pipeline import default_pipeline
from code_factory.status import Status
from code_factory.watchdog_checks import (
    UnreadableTask,
    WatchdogSnapshot,
    entered_at,
    task_event_alerts,
)

CONFIG = FactoryConfig(target=TargetConfig(repo_url="git@github.com:o/r.git"))
PR_URL = "https://github.com/o/r/pull/7"
GATE_STAGE = "review"


def journal_entry(stage: str, status: Status, minutes: int) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW + timedelta(minutes=minutes),
        from_stage=None,
        from_status=None,
        to_stage=stage,
        to_status=status,
        reason="test",
    )


def snapshot_for(
    task: Task,
    *,
    questions: str | None = None,
    entered_minutes: int | None = 0,
    pipeline: Pipeline | None = None,
) -> WatchdogSnapshot:
    entered = None if entered_minutes is None else FIXED_NOW + timedelta(minutes=entered_minutes)
    return WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        tasks=[task],
        pipelines={task.id: pipeline or default_pipeline()},
        entered={task.id: entered},
        questions={task.id: questions},
    )


def only_alert(snapshot: WatchdogSnapshot):  # type: ignore[no-untyped-def]
    [alert] = task_event_alerts(snapshot)
    return alert


def test_entered_at_is_the_newest_entry_matching_the_current_state() -> None:
    task = make_task(Status.FAILED, stage="implement")
    journal = [
        journal_entry("implement", Status.FAILED, 1),
        journal_entry("implement", Status.QUEUED, 2),
        journal_entry("implement", Status.FAILED, 3),
        journal_entry("verify_cmd", Status.RUNNING, 4),
    ]

    assert entered_at(task, journal) == FIXED_NOW + timedelta(minutes=3)


def test_entered_at_is_none_without_a_matching_entry() -> None:
    task = make_task(Status.FAILED, stage="implement")

    assert entered_at(task, [journal_entry("implement", Status.QUEUED, 1)]) is None
    assert entered_at(task, []) is None


def test_a_task_waiting_at_the_publish_gate_alerts_with_the_pr_url() -> None:
    task = make_task(Status.WAITING, stage=GATE_STAGE).model_copy(update={"pr_url": PR_URL})

    alert = only_alert(snapshot_for(task))

    assert alert.evidence == PR_URL
    assert alert.subject == "T-0001 Sample task"
    assert (alert.task_id, alert.stage, alert.status) == ("T-0001", GATE_STAGE, "waiting")
    assert alert.key == f"task:T-0001:{GATE_STAGE}:waiting:{FIXED_NOW.isoformat()}"


def test_a_task_waiting_at_an_agent_gate_alerts_to_approve_or_reject() -> None:
    task = make_task(Status.WAITING, stage="plan")

    assert only_alert(snapshot_for(task)).evidence == "waiting for approve or reject"


def test_a_blocked_task_alerts_with_its_questions() -> None:
    task = make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING)

    assert only_alert(snapshot_for(task, questions="Which\ndatabase?")).evidence == (
        "Which\ndatabase?"
    )


def test_a_blocked_task_without_questions_says_it_needs_an_answer() -> None:
    task = make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING)

    assert only_alert(snapshot_for(task)).evidence == "needs a human answer"


def test_a_failed_task_alerts_with_its_last_error() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="agent crashed")

    assert only_alert(snapshot_for(task)).evidence == "agent crashed"


def test_a_failed_task_without_last_error_says_so() -> None:
    task = make_task(Status.FAILED, stage="implement")

    assert only_alert(snapshot_for(task)).evidence == "failed without last_error"


def test_a_new_entry_time_is_a_new_alert_key() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="boom")

    first = only_alert(snapshot_for(task, entered_minutes=0))
    second = only_alert(snapshot_for(task, entered_minutes=30))

    assert first.key != second.key


def test_an_unknown_entry_time_keys_the_alert_as_unknown() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="boom")

    assert only_alert(snapshot_for(task, entered_minutes=None)).key.endswith(":unknown")


@pytest.mark.parametrize(
    "status",
    [Status.HELD, Status.QUEUED, Status.RUNNING, Status.DONE, Status.CANCELLED],
)
def test_statuses_that_need_no_human_yield_no_alert(status: Status) -> None:
    task = make_task(status, stage="implement", resume_status=resume_for(status))

    assert task_event_alerts(snapshot_for(task)) == []


def test_an_unreadable_task_alerts_once_per_message() -> None:
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        unreadable=[
            UnreadableTask("T-0002-bad", "task.yaml is not valid YAML"),
            UnreadableTask("T-0002-bad", "task.yaml is invalid: stage"),
        ],
    )

    first, second = task_event_alerts(snapshot)

    assert first.subject == "T-0002-bad unreadable"
    assert first.evidence == "task.yaml is not valid YAML"
    assert first.task_id is None
    assert first.key.startswith("unreadable:T-0002-bad:")
    assert first.key != second.key
    assert task_event_alerts(snapshot)[0].key == first.key


def test_tasks_are_alerted_in_id_order() -> None:
    later = make_task(Status.FAILED, task_id="T-0009", stage="implement")
    earlier = make_task(Status.FAILED, task_id="T-0002", stage="implement")
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        tasks=[later, earlier],
        pipelines={later.id: default_pipeline(), earlier.id: default_pipeline()},
    )

    assert [a.task_id for a in task_event_alerts(snapshot)] == ["T-0002", "T-0009"]
