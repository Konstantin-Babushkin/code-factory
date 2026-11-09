import json
import re
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, snapshot_store

from code_factory.models import JournalEntry, Pipeline, StageKind, StageSpec, Task
from code_factory.status import Status
from code_factory.task_store import TaskStore

S = Status
PARKED_RESUME = {S.HELD: S.QUEUED, S.BLOCKED: S.RUNNING}
NOTES = "SECRET-NOTES-TEXT use the cap"
BRIEF = "SECRET-BRIEF-TEXT"


def parked_or_plain(status: Status, task_id: str = "T-0001", stage: str = "discuss") -> Task:
    return make_task(status, stage=stage, task_id=task_id, resume_status=PARKED_RESUME.get(status))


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


def test_approve_moves_waiting_task_to_the_next_stage_queued(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="discuss"))

    code, out, _ = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 0
    assert out.strip() == "T-0001: discuss:waiting -> plan:queued"
    approved = store.load_task("T-0001")
    assert (approved.stage, approved.status) == ("plan", S.QUEUED)
    [entry] = new_journal(store, "T-0001")
    assert (entry.from_stage, entry.from_status) == ("discuss", S.WAITING)
    assert (entry.to_stage, entry.to_status) == ("plan", S.QUEUED)
    assert entry.reason == "operator approve"


def test_approve_at_the_last_stage_finishes_the_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="review"))

    code, out, _ = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 0
    assert out.strip() == "T-0001: review:waiting -> done"
    done = store.load_task("T-0001")
    assert (done.stage, done.status) == (None, S.DONE)
    [entry] = new_journal(store, "T-0001")
    assert (entry.to_stage, entry.to_status) == (None, S.DONE)


def test_reject_keeps_the_stage_and_appends_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="plan"))

    code, out, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    assert out.strip() == "T-0001: plan:waiting -> plan:queued"
    rejected = store.load_task("T-0001")
    assert (rejected.stage, rejected.status) == ("plan", S.QUEUED)
    brief = store.read_artifacts("T-0001").brief
    assert re.search(r"\n## Reject notes \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", brief)
    assert brief.endswith(f"\n\n{NOTES}\n")
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject"


def test_reject_at_review_returns_to_the_on_reject_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="review"))

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    rejected = store.load_task("T-0001")
    assert (rejected.stage, rejected.status) == ("implement", S.QUEUED)
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject"


def test_reject_with_respec_returns_to_the_first_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(
        tmp_path, make_task(S.WAITING, stage="review", stage_attempts={"verify_cmd": 2})
    )

    code, _, _ = run_cli(
        capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES, "--respec"
    )

    assert code == 0
    rejected = store.load_task("T-0001")
    assert (rejected.stage, rejected.status) == ("discuss", S.QUEUED)
    assert rejected.stage_attempts == {"verify_cmd": 2}
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject respec"


def test_hold_remembers_status_and_resume_returns_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.RUNNING, stage="implement"))

    code, out, _ = run_cli(capsys, *base_args(store), "hold", "T-0001")
    assert code == 0
    assert out.strip() == "T-0001: implement:running -> implement:held"
    held = store.load_task("T-0001")
    assert (held.stage, held.status, held.resume_status) == ("implement", S.HELD, S.RUNNING)

    code, out, _ = run_cli(capsys, *base_args(store), "resume", "T-0001")
    assert code == 0
    assert out.strip() == "T-0001: implement:held -> implement:running"
    resumed = store.load_task("T-0001")
    assert (resumed.stage, resumed.status, resumed.resume_status) == ("implement", S.RUNNING, None)
    assert [e.reason for e in new_journal(store, "T-0001")] == ["operator hold", "operator resume"]


@pytest.mark.parametrize("status", [S.HELD, S.BLOCKED])
def test_hold_refused_on_held_and_blocked(
    status: Status, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, parked_or_plain(status))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "hold", "T-0001")

    assert code == 1
    assert "code-factory: " in err
    assert snapshot_store(store.tasks_dir) == before


@pytest.mark.parametrize("status", [S.QUEUED, S.HELD, S.FAILED, S.BLOCKED, S.WAITING])
def test_cancel_from_any_non_finished_status(
    status: Status, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, parked_or_plain(status))

    code, out, _ = run_cli(capsys, *base_args(store), "cancel", "T-0001")

    assert code == 0
    assert out.strip() == f"T-0001: discuss:{status} -> cancelled"
    cancelled = store.load_task("T-0001")
    assert (cancelled.stage, cancelled.status, cancelled.resume_status) == (None, S.CANCELLED, None)
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator cancel"
    assert (entry.to_stage, entry.to_status) == (None, S.CANCELLED)


@pytest.mark.parametrize("status", [S.DONE, S.CANCELLED])
def test_cancel_refused_on_done_and_cancelled(
    status: Status, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(status))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "cancel", "T-0001")

    assert code == 1
    assert f"illegal transition: {status} + cancel" in err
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
        make_task(S.QUEUED),
        make_task(S.WAITING, task_id="T-0002"),
        parked_or_plain(S.BLOCKED, task_id="T-0003"),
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
    store = store_with(tmp_path, make_task(S.WAITING))
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001")

    assert code == 2
    assert snapshot_store(store.tasks_dir) == before


def test_command_on_a_task_whose_stage_left_its_pipeline_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "store")
    other = Pipeline(
        stages=[StageSpec(name="build", kind=StageKind.AGENT, prompt="build.md")],
        prompts={"build": "$task"},
    )
    seed_task(store, make_task(S.WAITING, stage="discuss"), pipeline=other)
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 1
    assert "stage discuss not in pipeline.yaml" in err
    assert snapshot_store(store.tasks_dir) == before


def test_transition_logs_structured_line_without_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="review", attempt=3))

    code, _, err = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    [line] = [log for log in json_log_lines(err) if log["event"] == "task transition"]
    assert line["task_id"] == "T-0001"
    assert line["from_stage"] == "review"
    assert line["from_status"] == "waiting"
    assert line["to_stage"] == "implement"
    assert line["to_status"] == "queued"
    assert line["reason"] == "operator reject"
    assert line["attempt"] == 3
    assert "SECRET" not in err
    assert "use the cap" not in err


def test_add_logs_task_created(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = init_store(tmp_path / "store")

    code, _, err = run_cli(capsys, *base_args(store), "add", "Log me")

    assert code == 0
    [line] = [log for log in json_log_lines(err) if log["event"] == "task created"]
    assert line["task_id"] == "T-0001"
    assert line["to_stage"] == "discuss"
    assert line["to_status"] == "queued"
    assert line["reason"] == "created"
    assert line["attempt"] == 0
    assert "Log me" not in err


def test_refused_transition_logs_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED, attempt=2))

    code, _, err = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 1
    [line] = [log for log in json_log_lines(err) if log["event"] == "transition refused"]
    assert line["task_id"] == "T-0001"
    assert line["from_stage"] == "discuss"
    assert line["from_status"] == "queued"
    assert line["reason"] == "approve"
    assert line["attempt"] == 2
