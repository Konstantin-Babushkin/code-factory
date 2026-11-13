from dataclasses import dataclass

import pytest
from factories import FIXED_NOW, make_task

from code_factory.lifecycle import (
    Approve,
    Cancel,
    Dispatch,
    Event,
    Hold,
    Resume,
    RunFailed,
    StageDone,
    stage_spec,
    transition,
)
from code_factory.models import (
    Organize,
    Outcome,
    RunLease,
    RunSession,
    Task,
    ThreadOutboxEntry,
    ThreadUpdate,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import Status
from code_factory.thread_status import (
    TITLE_LIMIT,
    session_archive_entry,
    task_number,
    thread_outbox_entry,
    thread_title,
    thread_update,
)

S = Status
PIPELINE = default_pipeline()
MAX_ATTEMPTS = 3
MAX_AMBIGUITY = 0.2


def leased(stage: str) -> Task:
    run = RunLease(id=f"{stage}:1", run_dir=f"01-{stage}")
    return make_task(S.RUNNING, stage=stage, run=run, title="client error branch tests")


def finished_stage(stage: str, outcome: Outcome) -> StageDone:
    return StageDone(f"{stage}:1", outcome, MAX_ATTEMPTS, MAX_AMBIGUITY)


@dataclass(frozen=True)
class Row:
    before: Task
    event: Event
    title: str
    organize: Organize | None


ROWS = {
    "stage ok to the next stage settles": Row(
        leased("implement"),
        finished_stage("implement", Outcome.OK),
        "0001 rebase · client error branch tests",
        Organize.SETTLE,
    ),
    "discuss ok into a gate marks unread": Row(
        leased("discuss"),
        finished_stage("discuss", Outcome.OK),
        "0001 discuss · client error branch tests",
        Organize.MARK_UNREAD,
    ),
    "run_checks failing back to implement keeps the failed stage": Row(
        leased("run_checks"),
        finished_stage("run_checks", Outcome.FAIL),
        "0001 run_checks ✗ · client error branch tests",
        None,
    ),
    "a run that ends failed marks unread": Row(
        leased("implement"),
        RunFailed("implement:1", "crash", 1),
        "0001 implement ✗ · client error branch tests",
        Organize.MARK_UNREAD,
    ),
    "a blocked question marks unread": Row(
        leased("implement"),
        finished_stage("implement", Outcome.QUESTIONS),
        "0001 implement · client error branch tests",
        Organize.MARK_UNREAD,
    ),
    "a merged pr to done archives": Row(
        make_task(S.WAITING, stage="human_review", title="client error branch tests"),
        Approve(),
        "0001 done · client error branch tests",
        Organize.ARCHIVE,
    ),
    "cancel archives under the cancelled label": Row(
        leased("implement"),
        Cancel(),
        "0001 cancelled · client error branch tests",
        Organize.ARCHIVE,
    ),
    "approve from a gate to the next stage settles": Row(
        make_task(S.WAITING, stage="discuss", title="client error branch tests"),
        Approve(),
        "0001 plan · client error branch tests",
        Organize.SETTLE,
    ),
    "start leaves the thread alone": Row(
        make_task(S.QUEUED, stage="implement", title="client error branch tests"),
        Dispatch(RunLease(id="implement:1", run_dir="01-implement")),
        "0001 implement · client error branch tests",
        None,
    ),
    "hold leaves the thread alone": Row(
        make_task(S.QUEUED, stage="implement", title="client error branch tests"),
        Hold(),
        "0001 implement · client error branch tests",
        None,
    ),
    "resume leaves the thread alone": Row(
        make_task(
            S.HELD, stage="implement", resume_status=S.QUEUED, title="client error branch tests"
        ),
        Resume(),
        "0001 implement · client error branch tests",
        None,
    ),
}


def test_task_number_strips_the_prefix() -> None:
    assert task_number("T-0009") == "0009"
    assert task_number("T-12345") == "12345"


def test_thread_title_puts_the_number_then_the_label_then_the_work() -> None:
    title = thread_title("T-0003", "run_checks", "client error branch tests", is_failed=False)

    assert title == "0003 run_checks · client error branch tests"


def test_thread_title_marks_a_failed_stage() -> None:
    title = thread_title("T-0003", "run_checks", "client error branch tests", is_failed=True)

    assert title == "0003 run_checks ✗ · client error branch tests"


def test_thread_title_for_a_finished_task_uses_the_status_label() -> None:
    assert thread_title("T-0003", "done", "x", is_failed=False) == "0003 done · x"


def test_thread_title_collapses_runs_of_whitespace_in_the_work() -> None:
    title = thread_title("T-0003", "plan", "two  words\n\tand   more", is_failed=False)

    assert title == "0003 plan · two words and more"


def test_thread_title_clips_a_long_title_to_the_limit_with_an_ellipsis() -> None:
    title = thread_title("T-0003", "implement", "word " * 50, is_failed=False)

    assert len(title) == TITLE_LIMIT
    assert title.endswith("…")


def test_thread_title_of_exactly_the_limit_is_not_clipped() -> None:
    prefix = "0003 plan · "
    work = "w" * (TITLE_LIMIT - len(prefix))

    title = thread_title("T-0003", "plan", work, is_failed=False)

    assert title == prefix + work
    assert len(title) == TITLE_LIMIT


@pytest.mark.parametrize("row", ROWS.values(), ids=ROWS.keys())
def test_thread_update_follows_the_transition(row: Row) -> None:
    after = transition(row.before, row.event, PIPELINE)
    from_stage = stage_spec(PIPELINE, row.before.stage) if row.before.stage else None

    update = thread_update(row.before, after, row.event, from_stage)

    assert update == ThreadUpdate(row.title, row.organize)


def test_a_task_without_a_thread_has_no_outbox_entry() -> None:
    before = leased("implement")
    event = finished_stage("implement", Outcome.OK)

    after = transition(before, event, PIPELINE)

    assert thread_outbox_entry(before, after, event, stage_spec(PIPELINE, "implement")) is None


def test_the_outbox_entry_names_the_thread_the_task_had_before_the_transition() -> None:
    before = leased("implement").model_copy(update={"thread_id": "thread-7"})
    event = finished_stage("implement", Outcome.OK)
    after = transition(before, event, PIPELINE).model_copy(update={"thread_id": None})

    entry = thread_outbox_entry(before, after, event, stage_spec(PIPELINE, "implement"))

    assert entry is not None
    assert (entry.task_id, entry.thread_id) == ("T-0001", "thread-7")
    assert (
        entry.title == thread_update(before, after, event, stage_spec(PIPELINE, "implement")).title
    )


SESSION_LEASE = RunLease(
    id="ai_review:1",
    run_dir="01-ai_review",
    session=RunSession(thread_id="mcp:9d54e1", branch="cf/T-0001-sample-task-01-ai_review"),
)
SESSION_BEFORE = make_task(
    S.RUNNING, stage="ai_review", run=SESSION_LEASE, title="client error branch tests"
)
SESSION_ENTRY = ThreadOutboxEntry(
    task_id="T-0001",
    thread_id="mcp:9d54e1",
    title="0001 ai_review session · client error branch tests",
    organize=Organize.ARCHIVE,
    is_session=True,
)
SESSION_ROWS = {
    "lease dropped": (
        SESSION_BEFORE,
        SESSION_BEFORE.model_copy(update={"run": None}),
        SESSION_ENTRY,
    ),
    "lease replaced by another id": (
        SESSION_BEFORE,
        SESSION_BEFORE.model_copy(
            update={"run": SESSION_LEASE.model_copy(update={"id": "ai_review:2"})}
        ),
        SESSION_ENTRY,
    ),
    "same lease with progress": (
        SESSION_BEFORE,
        SESSION_BEFORE.model_copy(
            update={"run": SESSION_LEASE.model_copy(update={"heartbeat_at": FIXED_NOW})}
        ),
        None,
    ),
    "lease without a session dropped": (
        leased("ai_review"),
        leased("ai_review").model_copy(update={"run": None}),
        None,
    ),
    "session lease started": (
        SESSION_BEFORE.model_copy(update={"run": None}),
        SESSION_BEFORE,
        None,
    ),
}


@pytest.mark.parametrize(
    ("before", "after", "expected"), SESSION_ROWS.values(), ids=SESSION_ROWS.keys()
)
def test_session_archive_entry_follows_the_lease(
    before: Task, after: Task, expected: ThreadOutboxEntry | None
) -> None:
    assert session_archive_entry(before, after) == expected
