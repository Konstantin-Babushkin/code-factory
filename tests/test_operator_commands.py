import json
import re
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, snapshot_store

from code_factory.models import JournalEntry, Task, TaskState
from code_factory.task_store import TaskStore

PARKED_RESUME = {TaskState.HELD: TaskState.QUEUED, TaskState.BLOCKED: TaskState.IMPLEMENTING}
NOTES = "SECRET-NOTES-TEXT use the cap"
BRIEF = "SECRET-BRIEF-TEXT"


def parked_or_plain(state: TaskState, task_id: str = "T-0001") -> Task:
    return make_task(state, task_id=task_id, resume_state=PARKED_RESUME.get(state))


def store_with(tmp_path: Path, *tasks: Task) -> TaskStore:
    store = init_store(tmp_path / "store")
    for task in tasks:
        seed_task(store, task, brief=BRIEF)
    return store


def base_args(store: TaskStore) -> list[str]:
    return ["--tasks-dir", str(store.tasks_dir)]


def new_journal(store: TaskStore, task_id: str) -> list[JournalEntry]:
    return store.read_journal(task_id)[1:]


def json_log_lines(stderr: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in stderr.splitlines() if line.startswith("{")]


def test_approve_moves_awaiting_approval_to_approved(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_APPROVAL))

    code, out, _ = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 0
    assert out.strip() == "T-0001: awaiting_approval -> approved"
    assert store.load_task("T-0001").state is TaskState.APPROVED
    [entry] = new_journal(store, "T-0001")
    assert entry.from_state is TaskState.AWAITING_APPROVAL
    assert entry.to_state is TaskState.APPROVED
    assert entry.reason == "operator approve"


def test_reject_from_awaiting_approval_returns_to_queued_with_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_APPROVAL))

    code, out, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    assert out.strip() == "T-0001: awaiting_approval -> queued"
    assert store.load_task("T-0001").state is TaskState.QUEUED
    brief = store.read_artifacts("T-0001").brief
    assert re.search(r"\n## Reject notes \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", brief)
    assert brief.endswith(f"\n\n{NOTES}\n")
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject"


def test_reject_from_awaiting_review_returns_to_implementing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_REVIEW))

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    assert store.load_task("T-0001").state is TaskState.IMPLEMENTING
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject"


def test_reject_with_respec_from_awaiting_review_returns_to_queued(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_REVIEW))

    code, _, _ = run_cli(
        capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES, "--respec"
    )

    assert code == 0
    assert store.load_task("T-0001").state is TaskState.QUEUED
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject respec"


def test_hold_remembers_state_and_resume_returns_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.IMPLEMENTING))

    code, out, _ = run_cli(capsys, *base_args(store), "hold", "T-0001")
    assert code == 0
    assert out.strip() == "T-0001: implementing -> held"
    held = store.load_task("T-0001")
    assert held.state is TaskState.HELD
    assert held.resume_state is TaskState.IMPLEMENTING

    code, out, _ = run_cli(capsys, *base_args(store), "resume", "T-0001")
    assert code == 0
    assert out.strip() == "T-0001: held -> implementing"
    resumed = store.load_task("T-0001")
    assert resumed.state is TaskState.IMPLEMENTING
    assert resumed.resume_state is None
    assert [e.reason for e in new_journal(store, "T-0001")] == ["operator hold", "operator resume"]


@pytest.mark.parametrize("state", [TaskState.HELD, TaskState.BLOCKED])
def test_hold_refused_on_held_and_blocked(
    state: TaskState, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, parked_or_plain(state))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "hold", "T-0001")

    assert code == 1
    assert "code-factory: " in err
    assert snapshot_store(store.tasks_dir) == before


@pytest.mark.parametrize(
    "state",
    [
        TaskState.QUEUED,
        TaskState.HELD,
        TaskState.FAILED,
        TaskState.BLOCKED,
        TaskState.AWAITING_REVIEW,
    ],
)
def test_cancel_from_any_non_terminal_state(
    state: TaskState, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, parked_or_plain(state))

    code, out, _ = run_cli(capsys, *base_args(store), "cancel", "T-0001")

    assert code == 0
    assert out.strip() == f"T-0001: {state} -> cancelled"
    cancelled = store.load_task("T-0001")
    assert cancelled.state is TaskState.CANCELLED
    assert cancelled.resume_state is None
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator cancel"


@pytest.mark.parametrize("state", [TaskState.DONE, TaskState.CANCELLED])
def test_cancel_refused_on_done_and_cancelled(
    state: TaskState, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(state))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "cancel", "T-0001")

    assert code == 1
    assert "code-factory: " in err
    assert snapshot_store(store.tasks_dir) == before


REFUSED_CASES = [
    pytest.param(("approve", "T-0001"), False, id="approve on queued"),
    pytest.param(("approve", "T-0099"), False, id="unknown id"),
    pytest.param(("approve", "../T-0002-sample-task"), False, id="path-like id"),
    pytest.param(("reject", "T-0002", "--notes", "   "), False, id="empty notes"),
    pytest.param(("approve", "T-0002"), True, id="lock held"),
    pytest.param(("hold", "T-0003"), False, id="hold on blocked"),
]


@pytest.mark.parametrize(("command", "is_lock_held"), REFUSED_CASES)
def test_refused_command_changes_nothing(
    command: tuple[str, ...],
    is_lock_held: bool,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = store_with(
        tmp_path,
        make_task(TaskState.QUEUED),
        make_task(TaskState.AWAITING_APPROVAL, task_id="T-0002"),
        parked_or_plain(TaskState.BLOCKED, task_id="T-0003"),
    )
    before = snapshot_store(store.tasks_dir)

    if is_lock_held:
        with store.tick_lock():
            code, _, err = run_cli(capsys, *base_args(store), *command)
    else:
        code, _, err = run_cli(capsys, *base_args(store), *command)

    assert code == 1
    assert "code-factory: " in err
    assert snapshot_store(store.tasks_dir) == before


def test_reject_without_notes_is_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_APPROVAL))
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001")

    assert code == 2
    assert snapshot_store(store.tasks_dir) == before


def test_transition_logs_structured_line_without_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_REVIEW, attempt=3))

    code, _, err = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    [line] = [log for log in json_log_lines(err) if log["event"] == "task transition"]
    assert line["task_id"] == "T-0001"
    assert line["from_state"] == "awaiting_review"
    assert line["to_state"] == "implementing"
    assert line["reason"] == "operator reject"
    assert line["attempt"] == 1
    assert "SECRET" not in err
    assert "use the cap" not in err


def test_add_logs_task_created(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = init_store(tmp_path / "store")

    code, _, err = run_cli(capsys, *base_args(store), "add", "Log me")

    assert code == 0
    [line] = [log for log in json_log_lines(err) if log["event"] == "task created"]
    assert line["task_id"] == "T-0001"
    assert line["to_state"] == "queued"
    assert line["reason"] == "created"
    assert line["attempt"] == 0
    assert "Log me" not in err


def test_refused_transition_logs_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.QUEUED, attempt=2))

    code, _, err = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 1
    [line] = [log for log in json_log_lines(err) if log["event"] == "transition refused"]
    assert line["task_id"] == "T-0001"
    assert line["from_state"] == "queued"
    assert line["reason"] == "approve"
    assert line["attempt"] == 2
