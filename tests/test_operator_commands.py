import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW, init_store, make_task, run_cli, seed_task, snapshot_store
from fakes import FakeAgentIDE

from code_factory.models import (
    FailureKind,
    JournalEntry,
    Pipeline,
    StageKind,
    StageSpec,
    Task,
    UsagePause,
)
from code_factory.operations import Actor, Operations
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


def test_reject_at_a_gate_journals_human_rejected_and_approve_journals_no_kind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="plan"))

    run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)
    rejected = new_journal(store, "T-0001")[-1]
    store.save_task(store.load_task("T-0001").model_copy(update={"status": S.WAITING}))
    run_cli(capsys, *base_args(store), "approve", "T-0001")
    approved = new_journal(store, "T-0001")[-1]

    assert rejected.failure is FailureKind.HUMAN_REJECTED
    assert approved.failure is None
    assert NOTES not in rejected.model_dump_json()


def test_operator_approve_journals_event_approve(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="discuss"))

    run_cli(capsys, *base_args(store), "approve", "T-0001")

    [entry] = new_journal(store, "T-0001")
    assert (entry.event, entry.outcome) == ("approve", None)


def test_approve_at_the_last_stage_finishes_the_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="human_review"))

    code, out, _ = run_cli(capsys, *base_args(store), "approve", "T-0001")

    assert code == 0
    assert out.strip() == "T-0001: human_review:waiting -> done"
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
    brief = store.read_brief("T-0001")
    assert re.search(r"\n## Reject notes \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", brief)
    assert brief.endswith(f"\n\n{NOTES}\n")
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator reject"


def test_reject_at_review_returns_to_the_on_reject_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="human_review"))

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
        tmp_path, make_task(S.WAITING, stage="human_review", stage_attempts={"run_checks": 2})
    )

    code, _, _ = run_cli(
        capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES, "--respec"
    )

    assert code == 0
    rejected = store.load_task("T-0001")
    assert (rejected.stage, rejected.status) == ("discuss", S.QUEUED)
    assert rejected.stage_attempts == {"run_checks": 2}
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
    store = store_with(tmp_path, make_task(S.WAITING, stage="human_review", attempt=3))

    code, _, err = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    [line] = [log for log in json_log_lines(err) if log["event"] == "task transition"]
    assert line["task_id"] == "T-0001"
    assert line["from_stage"] == "human_review"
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


ANSWER_TEXT = "Use SQLite"
RETRY_REFUSED = [S.QUEUED, S.RUNNING, S.WAITING, S.BLOCKED, S.HELD, S.DONE, S.CANCELLED]


def blocked_task() -> Task:
    return make_task(S.BLOCKED, stage="discuss", resume_status=S.QUEUED)


def failed_task() -> Task:
    return make_task(
        S.FAILED,
        stage="run_checks",
        attempt=3,
        stage_attempts={"run_checks": 3},
        last_error="tests red",
    )


def answers_file(tmp_path: Path, text: str = ANSWER_TEXT) -> Path:
    path = tmp_path / "answers.md"
    path.write_text(text, encoding="utf-8")
    return path


def task_file(store: TaskStore, task_id: str, *parts: str) -> Path:
    [task_dir] = [p for p in store.tasks_dir.iterdir() if p.name.startswith(f"{task_id}-")]
    return task_dir.joinpath(*parts)


def test_answer_requeues_a_blocked_task_and_records_the_answers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())

    code, out, _ = run_cli(
        capsys, *base_args(store), "answer", "T-0001", "--file", str(answers_file(tmp_path))
    )

    assert code == 0
    assert out.strip() == "T-0001: discuss:blocked -> discuss:queued"
    answered = store.load_task("T-0001")
    assert (answered.stage, answered.status, answered.resume_status) == (
        "discuss",
        S.QUEUED,
        None,
    )
    answers = task_file(store, "T-0001", "answers.md").read_text(encoding="utf-8")
    assert re.search(r"\n## Answers \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", answers)
    assert answers.endswith(f"\n\n{ANSWER_TEXT}\n")
    feedback = store.read_feedback("T-0001", "discuss")
    assert feedback.startswith("Operator answers:")
    assert ANSWER_TEXT in feedback
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator answer"


def test_operator_answer_journals_event_answer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())

    run_cli(capsys, *base_args(store), "answer", "T-0001", "--file", str(answers_file(tmp_path)))

    [entry] = new_journal(store, "T-0001")
    assert (entry.event, entry.outcome) == ("answer", None)


def test_journal_line_without_event_still_parses() -> None:
    line = (
        '{"at":"2026-01-01T00:00:00Z","from_stage":null,"from_status":null,'
        '"to_stage":"discuss","to_status":"queued","reason":"created"}'
    )

    entry = JournalEntry.model_validate_json(line)

    assert (entry.event, entry.outcome) == (None, None)


def test_second_answer_appends_a_second_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())
    run_cli(capsys, *base_args(store), "answer", "T-0001", "--file", str(answers_file(tmp_path)))
    store.save_transition(
        store.load_task("T-0001").model_copy(
            update={"status": S.BLOCKED, "resume_status": S.QUEUED}
        ),
        JournalEntry(
            at=FIXED_NOW,
            from_stage="discuss",
            from_status=S.QUEUED,
            to_stage="discuss",
            to_status=S.BLOCKED,
            reason="seeded",
        ),
    )

    code, _, _ = run_cli(
        capsys,
        *base_args(store),
        "answer",
        "T-0001",
        "--file",
        str(answers_file(tmp_path, "Second answer")),
    )

    assert code == 0
    answers = task_file(store, "T-0001", "answers.md").read_text(encoding="utf-8")
    assert answers.count("## Answers ") == 2
    assert answers.endswith("Second answer\n")
    assert ANSWER_TEXT in answers


def test_answer_with_an_empty_file_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(
        capsys,
        *base_args(store),
        "answer",
        "T-0001",
        "--file",
        str(answers_file(tmp_path, "  \n")),
    )

    assert code == 1
    assert "answer needs a non-empty --file" in err
    assert snapshot_store(store.tasks_dir) == before


def test_answer_with_an_unreadable_file_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())
    before = snapshot_store(store.tasks_dir)
    missing = tmp_path / "nope.md"

    code, _, err = run_cli(capsys, *base_args(store), "answer", "T-0001", "--file", str(missing))

    assert code == 1
    assert f"code-factory: cannot read answers {missing}" in err
    assert snapshot_store(store.tasks_dir) == before


def test_answer_on_a_task_that_is_not_blocked_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(
        capsys, *base_args(store), "answer", "T-0001", "--file", str(answers_file(tmp_path))
    )

    assert code == 1
    assert "illegal transition" in err
    assert snapshot_store(store.tasks_dir) == before
    assert not task_file(store, "T-0001", "answers.md").exists()


def test_answer_while_the_tick_lock_is_held_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, blocked_task())
    before = snapshot_store(store.tasks_dir)

    with store.tick_lock():
        code, _, err = run_cli(
            capsys, *base_args(store), "answer", "T-0001", "--file", str(answers_file(tmp_path))
        )

    assert code == 1
    assert "is held by another process" in err
    assert snapshot_store(store.tasks_dir) == before


def test_reject_notes_become_feedback_for_the_rerun_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="human_review"))

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 0
    feedback = store.read_feedback("T-0001", "implement")
    assert feedback.startswith("Operator reject notes:")
    assert NOTES in feedback
    assert store.read_brief("T-0001").endswith(f"\n\n{NOTES}\n")


def test_refused_reject_writes_no_feedback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED, stage="human_review"))
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "reject", "T-0001", "--notes", NOTES)

    assert code == 1
    assert snapshot_store(store.tasks_dir) == before


def test_retry_sends_a_failed_task_back_to_the_failed_stage_with_fresh_counters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, failed_task())

    code, out, _ = run_cli(capsys, *base_args(store), "retry", "T-0001")

    assert code == 0
    assert out.strip() == "T-0001: run_checks:failed -> run_checks:queued"
    retried = store.load_task("T-0001")
    assert (retried.stage, retried.status) == ("run_checks", S.QUEUED)
    assert retried.stage_attempts == {}
    assert retried.attempt == 0
    assert retried.run is None
    assert retried.last_error is None
    assert retried.not_before is None
    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "operator retry"


def test_second_retry_is_refused_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, failed_task())
    run_cli(capsys, *base_args(store), "retry", "T-0001")
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "retry", "T-0001")

    assert code == 1
    assert "illegal transition" in err
    assert snapshot_store(store.tasks_dir) == before


@pytest.mark.parametrize("status", RETRY_REFUSED)
def test_retry_refused_unless_failed(
    status: Status, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, parked_or_plain(status))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "retry", "T-0001")

    assert code == 1
    assert "illegal transition" in err
    assert snapshot_store(store.tasks_dir) == before


def test_retry_while_the_tick_lock_is_held_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, failed_task())
    before = snapshot_store(store.tasks_dir)

    with store.tick_lock():
        code, _, err = run_cli(capsys, *base_args(store), "retry", "T-0001")

    assert code == 1
    assert "is held by another process" in err
    assert snapshot_store(store.tasks_dir) == before


def task_dirs_snapshot(store: TaskStore) -> dict[str, bytes]:
    return {name: data for name, data in snapshot_store(store.tasks_dir).items() if name != "STOP"}


def test_stop_creates_the_sentinel_and_start_removes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED))
    before = task_dirs_snapshot(store)

    code, out, _ = run_cli(capsys, *base_args(store), "stop")
    assert code == 0
    assert out.strip() == "stopped: tick does nothing until code-factory start"
    assert store.is_stopped()

    code, out, _ = run_cli(capsys, *base_args(store), "start")
    assert code == 0
    assert out.strip() == "started"
    assert not store.is_stopped()
    assert task_dirs_snapshot(store) == before


def test_second_stop_reports_already_stopped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)
    run_cli(capsys, *base_args(store), "stop")

    code, out, _ = run_cli(capsys, *base_args(store), "stop")

    assert code == 0
    assert out.strip() == "already stopped"
    assert store.is_stopped()


def test_start_without_stop_reports_not_stopped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)

    code, out, _ = run_cli(capsys, *base_args(store), "start")

    assert code == 0
    assert out.strip() == "not stopped"


def test_stop_start_stop_ends_stopped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = store_with(tmp_path)

    codes = [run_cli(capsys, *base_args(store), name)[0] for name in ("stop", "start", "stop")]

    assert codes == [0, 0, 0]
    assert store.is_stopped()


def test_drain_creates_its_sentinel_and_undrain_removes_it_without_stopping(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED))
    before = task_dirs_snapshot(store)

    code, out, _ = run_cli(capsys, *base_args(store), "drain")
    assert code == 0
    assert out.strip() == (
        "draining: started tasks continue, nothing new starts until code-factory undrain"
    )
    assert store.is_draining()
    assert not store.is_stopped()

    code, out, _ = run_cli(capsys, *base_args(store), "undrain")
    assert code == 0
    assert out.strip() == "undrained"
    assert not store.is_draining()
    assert task_dirs_snapshot(store) == before


def test_second_drain_and_undrain_without_drain_report_no_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)

    assert run_cli(capsys, *base_args(store), "undrain")[1].strip() == "not draining"
    run_cli(capsys, *base_args(store), "drain")
    assert run_cli(capsys, *base_args(store), "drain")[1].strip() == "already draining"


def test_stop_works_with_a_corrupt_factory_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)
    (store.tasks_dir / "factory.yaml").write_text(": : not yaml [", encoding="utf-8")

    code, _, _ = run_cli(capsys, *base_args(store), "stop")

    assert code == 0
    assert store.is_stopped()


def test_stop_and_start_work_while_the_tick_lock_is_held(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)

    with store.tick_lock():
        stop_code, _, _ = run_cli(capsys, *base_args(store), "stop")
        assert store.is_stopped()
        start_code, _, _ = run_cli(capsys, *base_args(store), "start")

    assert (stop_code, start_code) == (0, 0)
    assert not store.is_stopped()


def test_stop_and_start_log_the_estop_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)

    _, _, set_err = run_cli(capsys, *base_args(store), "stop")
    _, _, unchanged_err = run_cli(capsys, *base_args(store), "stop")
    _, _, cleared_err = run_cli(capsys, *base_args(store), "start")

    assert [log["event"] for log in json_log_lines(set_err)] == ["estop set"]
    assert [log["event"] for log in json_log_lines(unchanged_err)] == ["estop unchanged"]
    assert [log["event"] for log in json_log_lines(cleared_err)] == ["estop cleared"]


def pause_until(store: TaskStore, until: datetime) -> None:
    store.write_usage_pause(
        UsagePause(
            until=until,
            hit_at=until - timedelta(minutes=60),
            task_id="T-0001",
            run_id="implement:1",
        )
    )


def test_unpause_clears_the_pause_and_logs_only_when_one_existed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = store_with(tmp_path)
    pause_until(store, datetime.now(UTC) + timedelta(minutes=30))
    operations = Operations(store, now=lambda: datetime.now(UTC), ide=FakeAgentIDE())

    with caplog.at_level("INFO"):
        first = operations.unpause()
        second = operations.unpause()

    assert (first, second) == (True, False)
    assert [r.message for r in caplog.records].count("usage pause cleared") == 1


def test_dry_run_skips_every_task_while_paused_and_dispatches_once_expired(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.QUEUED))
    pause_until(store, datetime.now(UTC) + timedelta(minutes=30))

    _, paused, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")
    pause_until(store, datetime.now(UTC) - timedelta(minutes=1))
    _, expired, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert paused.strip() == "T-0001  skip  -  usage_limit"
    assert expired.strip() == "T-0001  dispatch  discuss  slot_free"


def manager_operations(store: TaskStore) -> Operations:
    return Operations(store, now=lambda: FIXED_NOW, ide=FakeAgentIDE())


def test_manager_approve_journals_reason_manager_approve(tmp_path: Path) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="discuss"))

    manager_operations(store).approve("T-0001", actor=Actor.MANAGER)

    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "manager approve"
    assert entry.event == "approve"


def test_manager_reject_writes_manager_feedback_and_counts_no_attempt(tmp_path: Path) -> None:
    task = make_task(S.WAITING, stage="human_review")
    store = store_with(tmp_path, task)

    change = manager_operations(store).reject(
        "T-0001", NOTES, needs_respec=False, actor=Actor.MANAGER
    )

    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "manager reject"
    assert change.task.attempt == task.attempt
    feedback = store.read_feedback("T-0001", "implement")
    assert feedback.startswith("Manager reject notes:")
    assert NOTES in feedback
    brief = store.read_brief("T-0001")
    assert re.search(r"\n## Manager reject notes \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", brief)
    assert "\n## Reject notes " not in brief


def test_manager_reject_with_respec_journals_manager_reject_respec(tmp_path: Path) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="plan"))

    manager_operations(store).reject("T-0001", NOTES, needs_respec=True, actor=Actor.MANAGER)

    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "manager reject respec"


def test_manager_answer_writes_manager_feedback(tmp_path: Path) -> None:
    store = store_with(tmp_path, blocked_task())

    manager_operations(store).answer("T-0001", ANSWER_TEXT, actor=Actor.MANAGER)

    [entry] = new_journal(store, "T-0001")
    assert entry.reason == "manager answer"
    feedback = store.read_feedback("T-0001", "discuss")
    assert feedback.startswith("Manager answers:")
    assert ANSWER_TEXT in feedback
    answers = task_file(store, "T-0001", "answers.md").read_text(encoding="utf-8")
    assert re.search(r"\n## Manager answers \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\n\n", answers)
    assert "\n## Answers " not in answers
