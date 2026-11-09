import json
from collections import deque
from pathlib import Path

import pytest
from factories import fake_collaborators, init_store, run_cli, snapshot_store
from fakes import FakeAgentIDE, thread_state

from code_factory.models import ThreadState, ThreadStatus
from code_factory.ports import AgentIDEUnavailable
from code_factory.status import Status
from code_factory.task_store import TaskStore

TITLE = "Make retry cap configurable"
BRANCH = "cf/T-0001-make-retry-cap-configurable"
THREAD = "thread-1"
RUN_DIR = "01-discuss"
VALID_REPORT = {
    "outcome": "ok",
    "goal": "retry cap lives in factory.yaml",
    "acceptance_checks": ["cap read from config"],
    "ambiguity": 0.1,
    "spec_file": "/tasks/T-0001/spec.md",
}


def store_args(store: TaskStore) -> list[str]:
    return ["--tasks-dir", str(store.tasks_dir)]


def run_dir_of(store: TaskStore) -> Path:
    return store.run_dir_path("T-0001", RUN_DIR)


def queued_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> TaskStore:
    store = init_store(tmp_path / "tasks")
    code, _, _ = run_cli(capsys, *store_args(store), "add", TITLE)
    assert code == 0
    return store


def dispatched_store(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[TaskStore, FakeAgentIDE]:
    store = queued_store(tmp_path, capsys)
    fake = FakeAgentIDE()
    code, _, _ = run_cli(capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake))
    assert code == 0
    return store, fake


def write_report(tmp_path: Path, body: dict[str, object]) -> Path:
    path = tmp_path / "report-input.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def submit_report(
    capsys: pytest.CaptureFixture[str], store: TaskStore, tmp_path: Path, stage: str = "discuss"
) -> tuple[int, str, str]:
    file = write_report(tmp_path, VALID_REPORT)
    return run_cli(capsys, *store_args(store), "report", "T-0001", stage, "--file", str(file))


def idle_state(run_id: str) -> deque[ThreadState]:
    return deque([thread_state(THREAD, ThreadStatus.IDLE, branch=BRANCH, latest_run_id=run_id)])


def test_tick_saves_the_lease_and_facts_of_a_dispatched_agent_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)

    task = store.load_task("T-0001")

    assert (task.status, task.stage, task.attempt) == (Status.RUNNING, "discuss", 1)
    assert task.run is not None
    assert (task.run.id, task.run.run_dir) == ("discuss:1", RUN_DIR)
    assert task.run.sent_at is not None
    assert task.run.agent_run_id == "run-1"
    assert (task.thread_id, task.branch) == (THREAD, BRANCH)
    assert fake.started[0].spec.branch == BRANCH


def test_dispatch_sends_the_rendered_prompt_and_keeps_it_in_the_run_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)

    message = fake.started[0].message

    assert f"# {TITLE}" in message
    assert '"ambiguity"' in message
    assert (run_dir_of(store) / "prompt.md").read_text(encoding="utf-8") == message


def test_dispatch_journals_the_lease_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)

    last = store.read_journal("T-0001")[-1]

    assert (last.to_status, last.run_id, last.reason) == (Status.RUNNING, "discuss:1", "dispatch")


def test_report_validates_and_writes_only_the_run_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)
    before = snapshot_store(store.tasks_dir)

    code, _, _ = submit_report(capsys, store, tmp_path)

    assert code == 0
    after = snapshot_store(store.tasks_dir)
    report = run_dir_of(store) / "report.json"
    assert json.loads(report.read_text(encoding="utf-8"))["goal"] == VALID_REPORT["goal"]
    assert {k: v for k, v in after.items() if not k.endswith("report.json")} == before


def test_report_with_a_missing_field_is_rejected_with_the_field_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)
    invalid = {k: v for k, v in VALID_REPORT.items() if k != "goal"}

    code, _, err = run_cli(
        capsys,
        *store_args(store),
        "report",
        "T-0001",
        "discuss",
        "--file",
        str(write_report(tmp_path, invalid)),
    )

    assert code == 1
    assert err.startswith("code-factory: report for discuss rejected:")
    assert "goal" in err
    assert not (run_dir_of(store) / "report.json").exists()


def test_report_for_a_stage_that_is_not_running_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)

    code, _, err = submit_report(capsys, store, tmp_path, stage="plan")

    assert code == 1
    assert "report for plan rejected" in err
    assert not (run_dir_of(store) / "report.json").exists()


def test_report_for_a_queued_task_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = queued_store(tmp_path, capsys)
    before = snapshot_store(store.tasks_dir)

    code, _, err = submit_report(capsys, store, tmp_path)

    assert code == 1
    assert "report for discuss rejected" in err
    assert snapshot_store(store.tasks_dir) == before


def test_report_does_not_take_the_tick_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)

    with store.tick_lock():
        code, _, _ = submit_report(capsys, store, tmp_path)

    assert code == 0


def test_tick_applies_the_report_and_the_human_gate_leaves_the_task_waiting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    submit_report(capsys, store, tmp_path)
    fake.states[THREAD] = idle_state("run-1")

    code, out, _ = run_cli(
        capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake)
    )

    task = store.load_task("T-0001")
    last = store.read_journal("T-0001")[-1]
    assert code == 0
    assert (task.status, task.stage, task.run) == (Status.WAITING, "discuss", None)
    assert (last.reason, last.run_id) == ("stage done ok", "discuss:1")
    assert "T-0001  stage_done  discuss:waiting" in out


@pytest.mark.parametrize("scenario", ["older run id", "no report yet"])
def test_tick_leaves_the_task_alone_until_the_run_and_the_report_agree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], scenario: str
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    if scenario == "older run id":
        submit_report(capsys, store, tmp_path)
        fake.states[THREAD] = idle_state("run-0")
    else:
        fake.states[THREAD] = idle_state("run-1")
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake))

    assert code == 0
    assert snapshot_store(store.tasks_dir) == before
    assert store.load_task("T-0001").status is Status.RUNNING


def test_ide_failure_on_start_keeps_the_intent_and_exactly_one_dispatch_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = queued_store(tmp_path, capsys)
    fake = FakeAgentIDE(error=AgentIDEUnavailable("thread start", "down"))

    code, _, err = run_cli(
        capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake)
    )

    task = store.load_task("T-0001")
    assert code == 1
    assert "down" in err
    assert task.status is Status.RUNNING
    assert task.run is not None
    assert (task.run.sent_at, task.thread_id) == (None, None)
    assert [entry.reason for entry in store.read_journal("T-0001")] == ["created", "dispatch"]


def test_tick_on_a_store_without_tasks_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "tasks")

    code, _, _ = run_cli(capsys, *store_args(store), "tick")

    assert code == 0
