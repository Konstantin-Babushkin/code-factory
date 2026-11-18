import json
import logging
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

import fakes
import pytest
from factories import (
    SHAPED_GATE_NOTE,
    fake_collaborators,
    init_store,
    run_cli,
    snapshot_store,
    without_last_tick,
)
from fakes import FakeAgentIDE, thread_state

from code_factory import cli
from code_factory.clients.claude_usage import ClaudeUsageReader
from code_factory.clients.git import GitClient
from code_factory.clients.github import GitHubClient
from code_factory.models import ThreadState, ThreadStatus
from code_factory.ports import AgentIDEUnavailable
from code_factory.status import Status
from code_factory.task_store import TaskStore
from code_factory.tick import Tick
from code_factory.usage import CompositeUsage

TITLE = "Make retry cap configurable"
BRANCH = "cf/T-0001-make-retry-cap-configurable"
THREAD = "thread-1"
RUN_DIR = "01-discuss"
VALID_REPORT = {
    "outcome": "ok",
    "goal": "retry cap lives in factory.yaml",
    "acceptance_checks": ["cap read from config"],
    "ambiguity": 0.1,
    "e2e_waiver": "no behavior change",
    "gate_note": SHAPED_GATE_NOTE,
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


@pytest.fixture(autouse=True)
def real_worktrees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "worktrees"
    monkeypatch.setattr(fakes, "FAKE_WORKTREES_ROOT", root)
    monkeypatch.setattr(fakes, "FAKE_NOW", datetime.now(UTC))
    worktree = root / BRANCH.replace("/", "-")
    worktree.mkdir(parents=True)
    (worktree / "spec.md").write_text("# spec\n", encoding="utf-8")


def report_body(tmp_path: Path) -> dict[str, object]:
    spec = tmp_path / "worktrees" / BRANCH.replace("/", "-") / "spec.md"
    return {**VALID_REPORT, "spec_file": str(spec)}


def write_report(tmp_path: Path, body: dict[str, object]) -> Path:
    path = tmp_path / "report-input.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def submit_report(
    capsys: pytest.CaptureFixture[str], store: TaskStore, tmp_path: Path, stage: str = "discuss"
) -> tuple[int, str, str]:
    file = write_report(tmp_path, report_body(tmp_path))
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
    run_prefix = f"{store.run_dir_path('T-0001', RUN_DIR).relative_to(store.tasks_dir)}/"
    assert (run_dir_of(store) / "spec_file-spec.md").read_text(encoding="utf-8") == "# spec\n"
    assert {k: v for k, v in after.items() if not k.startswith(run_prefix)} == {
        k: v for k, v in before.items() if not k.startswith(run_prefix)
    }
    assert sorted(set(after) - set(before)) == [
        f"{run_prefix}report.json",
        f"{run_prefix}spec_file-spec.md",
    ]


def test_report_with_a_missing_field_is_rejected_with_the_field_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, _ = dispatched_store(tmp_path, capsys)
    invalid = {k: v for k, v in report_body(tmp_path).items() if k != "goal"}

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
    assert "code-factory: report for discuss rejected:" in err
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


def test_tick_leaves_the_task_alone_while_the_idle_thread_is_an_older_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    fake.states[THREAD] = idle_state("run-0")
    before = without_last_tick(snapshot_store(store.tasks_dir))

    code, _, _ = run_cli(capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake))

    assert code == 0
    assert without_last_tick(snapshot_store(store.tasks_dir)) == before
    assert store.load_task("T-0001").status is Status.RUNNING


def test_tick_finishes_the_stage_on_its_report_when_a_later_human_run_is_latest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    submit_report(capsys, store, tmp_path)
    fake.states[THREAD] = idle_state("run-9")

    code, _, _ = run_cli(capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake))

    task = store.load_task("T-0001")
    assert code == 0
    assert (task.status, task.stage) == (Status.WAITING, "discuss")
    assert store.read_journal("T-0001")[-1].reason == "stage done ok"


def test_tick_nudges_an_idle_thread_without_a_report_once_and_records_it_on_the_lease(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    fake.states[THREAD] = idle_state("run-1")

    code, _, _ = run_cli(capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake))

    task = store.load_task("T-0001")
    assert code == 0
    assert len(fake.sent) == 1
    assert task.status is Status.RUNNING
    assert task.run is not None
    assert (task.run.nudged, task.run.agent_run_id) == (True, "run-2")


def test_ide_failure_on_start_keeps_the_intent_and_exactly_one_dispatch_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = queued_store(tmp_path, capsys)
    fake = FakeAgentIDE(error=AgentIDEUnavailable("thread start", "down"))

    code, _, err = run_cli(
        capsys, *store_args(store), "tick", collaborators=fake_collaborators(fake)
    )

    task = store.load_task("T-0001")
    assert code == 0
    assert "ide unavailable; retried next tick" in err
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


def test_a_second_tick_with_nothing_new_dispatches_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store, fake = dispatched_store(tmp_path, capsys)
    before = without_last_tick(snapshot_store(store.tasks_dir))

    report = Tick(store, fake_collaborators(fake), lambda: datetime.now(UTC)).run()

    assert [decision for decision in report.decisions if decision.stage] == []
    assert report.applied == []
    assert without_last_tick(snapshot_store(store.tasks_dir)) == before


def test_a_tick_while_the_lock_is_held_does_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = queued_store(tmp_path, capsys)
    before = snapshot_store(store.tasks_dir)

    with store.tick_lock():
        code, out, _ = run_cli(capsys, *store_args(store), "tick")

    assert code == 0
    assert out.strip() == "tick skipped: lock held"
    assert snapshot_store(store.tasks_dir) == before


PHASE_LOG_KEYS = (
    "agent_run_id",
    "outcome",
    "run_dir",
    "health",
    "observed_minutes",
    "threshold_minutes",
    "not_before",
    "cost_usd",
    "model",
    "pr_state",
    "kind",
)


def test_log_formatter_keeps_every_key_the_phase_logs_and_drops_the_rest() -> None:
    record = logging.LogRecord("code_factory.tick", logging.INFO, __file__, 1, "msg", None, None)
    for key in PHASE_LOG_KEYS:
        setattr(record, key, f"value-{key}")
    record.prompt = "secret prompt text"

    payload = json.loads(cli.JsonLogFormatter().format(record))

    assert {key: payload[key] for key in PHASE_LOG_KEYS} == {
        key: f"value-{key}" for key in PHASE_LOG_KEYS
    }
    assert "prompt" not in payload


def test_log_formatter_keeps_worktree_and_git_context_keys() -> None:
    record = logging.makeLogRecord(
        {
            "name": "code_factory.stages.worktree",
            "msg": "m",
            "worktree": "/w",
            "base_ref": "origin/main",
            "base_sha": "abc",
            "operation": "git fetch",
            "error": "boom",
            "prompt": "p",
        }
    )

    payload = json.loads(cli.JsonLogFormatter().format(record))

    keys = ("worktree", "base_ref", "base_sha", "operation", "error")
    assert {key: payload[key] for key in keys} == {
        "worktree": "/w",
        "base_ref": "origin/main",
        "base_sha": "abc",
        "operation": "git fetch",
        "error": "boom",
    }
    assert "prompt" not in payload


def test_log_formatter_writes_the_traceback_only_when_the_record_has_exc_info() -> None:
    failing = logging.LogRecord(
        "code_factory.tick",
        logging.ERROR,
        __file__,
        1,
        "msg",
        None,
        (RuntimeError, RuntimeError("boom"), None),
    )
    plain = logging.LogRecord("code_factory.tick", logging.INFO, __file__, 1, "msg", None, None)

    with_traceback = json.loads(cli.JsonLogFormatter().format(failing))
    without_traceback = json.loads(cli.JsonLogFormatter().format(plain))

    assert "RuntimeError: boom" in with_traceback["traceback"]
    assert "traceback" not in without_traceback


def test_default_collaborators_construct_every_client_without_running_a_process(
    tmp_path: Path,
) -> None:
    collaborators = cli.default_collaborators({"PATH": "/bin", "HOME": "/h"}, tmp_path)

    assert isinstance(collaborators.code_host_for(Path("/r")), GitHubClient)
    assert isinstance(collaborators.source_control, GitClient)
    assert collaborators.environ == {"PATH": "/bin", "HOME": "/h"}
    assert isinstance(collaborators.usage, CompositeUsage)
    assert isinstance(collaborators.usage.reader_for("claudeAgent"), ClaudeUsageReader)
    assert isinstance(collaborators.usage.reader_for(None), ClaudeUsageReader)
    assert collaborators.usage.reader_for("codex") is None
