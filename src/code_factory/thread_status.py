from code_factory import lifecycle
from code_factory.models import (
    FAILED_MARK,
    TITLE_LIMIT,
    Organize,
    Outcome,
    StageSpec,
    Task,
    ThreadOutboxEntry,
    ThreadUpdate,
    session_title,
    task_number,
    thread_title,
)
from code_factory.status import FINISHED_STATUSES

__all__ = [
    "FAILED_MARK",
    "TITLE_LIMIT",
    "session_archive_entry",
    "session_title",
    "task_number",
    "thread_outbox_entry",
    "thread_title",
    "thread_update",
]


def thread_update(
    before: Task, after: Task, event: lifecycle.Event, from_stage: StageSpec | None
) -> ThreadUpdate:
    is_failed = lifecycle.failure_kind(event, from_stage) is not None
    label = _label(before if is_failed else after)
    title = thread_title(after.id, label, after.title, is_failed=is_failed)
    return ThreadUpdate(title, _organize(after, event))


def thread_outbox_entry(
    before: Task, after: Task, event: lifecycle.Event, from_stage: StageSpec | None
) -> ThreadOutboxEntry | None:
    thread_id = after.thread_id or before.thread_id
    if thread_id is None:
        return None
    update = thread_update(before, after, event, from_stage)
    return ThreadOutboxEntry(
        task_id=after.id, thread_id=thread_id, title=update.title, organize=update.organize
    )


def session_archive_entry(before: Task, after: Task) -> ThreadOutboxEntry | None:
    if before.run is None or before.run.session is None:
        return None
    if after.run is not None and after.run.id == before.run.id:
        return None
    return ThreadOutboxEntry(
        task_id=before.id,
        thread_id=before.run.session.thread_id,
        title=session_title(before.id, before.stage or "", before.title),
        organize=Organize.ARCHIVE,
        is_session=True,
    )


def _label(task: Task) -> str:
    return task.stage or task.status.value


def _organize(after: Task, event: lifecycle.Event) -> Organize | None:
    if after.status in FINISHED_STATUSES:
        return Organize.ARCHIVE
    if lifecycle.needs_human(after) is not None:
        return Organize.MARK_UNREAD
    match event:
        case lifecycle.StageDone(outcome=Outcome.OK) | lifecycle.Approve():
            return Organize.SETTLE if lifecycle.is_conveyor_work(after) else None
        case _:
            return None
