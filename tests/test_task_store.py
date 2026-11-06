import json
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from factories import FIXED_NOW, make_config, make_task

from code_factory import cli
from code_factory.models import JournalEntry, Task, TaskState
from code_factory.task_store import (
    ConfigError,
    LockHeldError,
    TaskArtifacts,
    TaskNotFoundError,
    TaskStore,
    TaskUnreadableError,
)


def make_entry(to_state: TaskState, from_state: TaskState | None, reason: str) -> JournalEntry:
    return JournalEntry(at=FIXED_NOW, from_state=from_state, to_state=to_state, reason=reason)


def make_store(tmp_path: Path) -> TaskStore:
    store = TaskStore(tmp_path / "store")
    store.initialize(make_config())
    return store


def create_queued(store: TaskStore) -> tuple[Task, Path]:
    task = make_task(TaskState.QUEUED)
    task_dir = store.create_task(task, "# brief\n", make_entry(TaskState.QUEUED, None, "created"))
    return task, task_dir


def test_save_transition_rewrites_task_and_appends_one_journal_line(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    aligning = task.model_copy(update={"state": TaskState.ALIGNING})
    store.save_transition(aligning, make_entry(TaskState.ALIGNING, TaskState.QUEUED, "dispatch"))
    held = aligning.model_copy(update={"state": TaskState.HELD, "resume_state": TaskState.ALIGNING})
    store.save_transition(held, make_entry(TaskState.HELD, TaskState.ALIGNING, "operator hold"))

    assert store.load_tasks().tasks == [held]
    journal = store.read_journal(task.id)
    assert [entry.to_state for entry in journal] == [
        TaskState.QUEUED,
        TaskState.ALIGNING,
        TaskState.HELD,
    ]


def test_interrupted_write_keeps_previous_task_yaml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    before = (task_dir / "task.yaml").read_bytes()
    journal_before = (task_dir / "journal.jsonl").read_bytes()
    entries_before = set(task_dir.iterdir())

    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("disk pulled")))
    with pytest.raises(OSError, match="disk pulled"):
        store.save_transition(
            task.model_copy(update={"state": TaskState.ALIGNING}),
            make_entry(TaskState.ALIGNING, TaskState.QUEUED, "dispatch"),
        )
    monkeypatch.undo()

    assert (task_dir / "task.yaml").read_bytes() == before
    assert (task_dir / "journal.jsonl").read_bytes() == journal_before
    assert set(task_dir.iterdir()) == entries_before


def test_state_is_written_before_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    monkeypatch.setattr(
        "code_factory.task_store.append_journal_line",
        Mock(side_effect=OSError("journal full")),
    )
    aligning = task.model_copy(update={"state": TaskState.ALIGNING})
    with pytest.raises(OSError, match="journal full"):
        store.save_transition(
            aligning, make_entry(TaskState.ALIGNING, TaskState.QUEUED, "dispatch")
        )
    monkeypatch.undo()

    assert store.load_tasks().tasks == [aligning]
    assert len(store.read_journal(task.id)) == 1


def test_create_task_rolls_back_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    next_id_before = store.next_task_id()

    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("disk pulled")))
    with pytest.raises(OSError, match="disk pulled"):
        create_queued(store)
    monkeypatch.undo()

    assert [p.name for p in store.tasks_dir.iterdir() if p.is_dir()] == []
    assert store.next_task_id() == next_id_before


def test_append_brief_notes_keeps_existing_text(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)

    store.append_brief_notes(task.id, "## Review notes 2026-11-06", "use the cap\n")

    assert (task_dir / "brief.md").read_text() == (
        "# brief\n\n## Review notes 2026-11-06\n\nuse the cap\n\n"
    )


def test_second_lock_holder_is_refused(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with store.tick_lock():
        with pytest.raises(LockHeldError) as refused, TaskStore(store.tasks_dir).tick_lock():
            pass
        assert refused.value.lock_path == store.tasks_dir / ".tick.lock"


def test_lock_is_reacquirable_after_release(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with store.tick_lock():
        pass
    with TaskStore(store.tasks_dir).tick_lock():
        pass

    assert (store.tasks_dir / ".tick.lock").is_file()


def test_initialize_creates_empty_lock_file(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    assert (store.tasks_dir / ".tick.lock").read_bytes() == b""


def write_task_yaml(directory: Path, **changes: object) -> None:
    payload = make_task(TaskState.QUEUED).model_dump(mode="json") | changes
    (directory / "task.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")


def fault_invalid_yaml(bad_dir: Path) -> None:
    (bad_dir / "task.yaml").write_text("key: [unclosed\n", encoding="utf-8")


def fault_schema_violation(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad", priority=0)


def fault_missing_file(bad_dir: Path) -> None:
    assert bad_dir.is_dir()


def fault_id_mismatch(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0005", slug="bad")


def fault_python_tag(bad_dir: Path) -> None:
    pwned = bad_dir.parent / "pwned"
    tag = f"!!python/object/apply:pathlib.Path.touch [!!python/object/apply:pathlib.Path [{pwned}]]"
    (bad_dir / "task.yaml").write_text(f"{tag}\n", encoding="utf-8")


MALFORMED_FAULTS = [
    pytest.param(fault_invalid_yaml, id="invalid yaml"),
    pytest.param(fault_schema_violation, id="schema violation (priority 0)"),
    pytest.param(fault_missing_file, id="missing task.yaml"),
    pytest.param(fault_id_mismatch, id="id does not match dir"),
    pytest.param(fault_python_tag, id="python tag rejected"),
]


@pytest.mark.parametrize("write_fault", MALFORMED_FAULTS)
def test_malformed_tasks_are_reported_and_others_load(
    tmp_path: Path, write_fault: Callable[[Path], None]
) -> None:
    store = make_store(tmp_path)
    good, _ = create_queued(store)
    bad_dir = store.tasks_dir / "T-0002-bad"
    bad_dir.mkdir()
    write_fault(bad_dir)

    loaded = store.load_tasks()

    assert loaded.tasks == [good]
    assert len(loaded.errors) == 1
    assert loaded.errors[0].path == bad_dir
    assert loaded.errors[0].message


def test_python_yaml_tag_is_not_executed(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    bad_dir = store.tasks_dir / "T-0001-bad"
    bad_dir.mkdir()
    fault_python_tag(bad_dir)

    loaded = store.load_tasks()

    assert len(loaded.errors) == 1
    assert not (store.tasks_dir / "pwned").exists()


def test_status_shows_load_error_and_good_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = make_store(tmp_path)
    good, _ = create_queued(store)
    bad_dir = store.tasks_dir / "T-0002-bad"
    bad_dir.mkdir()
    fault_invalid_yaml(bad_dir)
    base = ["--tasks-dir", str(store.tasks_dir)]

    assert cli.main([*base, "status", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [task["id"] for task in report["tasks"]] == [good.id]
    assert [error["path"] for error in report["errors"]] == [str(bad_dir)]
    assert report["errors"][0]["message"]

    assert cli.main([*base, "status"]) == 0
    assert "load error" in capsys.readouterr().out


def test_malformed_task_is_left_untouched(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    bad_dir = store.tasks_dir / "T-0001-bad"
    bad_dir.mkdir()
    fault_invalid_yaml(bad_dir)
    before = (bad_dir / "task.yaml").read_bytes()
    names_before = {p.name for p in bad_dir.iterdir()}

    store.load_tasks()
    assert cli.main(["--tasks-dir", str(store.tasks_dir), "status"]) == 0

    assert (bad_dir / "task.yaml").read_bytes() == before
    assert {p.name for p in bad_dir.iterdir()} == names_before


def test_load_task_returns_the_task(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.load_task(task.id) == task


def test_load_task_unknown_id_raises_not_found(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    create_queued(store)

    with pytest.raises(TaskNotFoundError):
        store.load_task("T-0099")


@pytest.mark.parametrize("task_id", ["../T-0001", "T-1/../x", "T-0001-sample-task", ""])
def test_load_task_rejects_path_like_id(tmp_path: Path, task_id: str) -> None:
    store = make_store(tmp_path)
    create_queued(store)

    with pytest.raises(TaskNotFoundError):
        store.load_task(task_id)
    with pytest.raises(TaskNotFoundError):
        store.read_journal(task_id)
    with pytest.raises(TaskNotFoundError):
        store.read_artifacts(task_id)


def test_load_task_malformed_raises_unreadable(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    bad_dir = store.tasks_dir / "T-0001-bad"
    bad_dir.mkdir()
    fault_invalid_yaml(bad_dir)

    with pytest.raises(TaskUnreadableError) as unreadable:
        store.load_task("T-0001")
    assert unreadable.value.path == bad_dir


def test_read_journal_returns_entries_in_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    aligning = task.model_copy(update={"state": TaskState.ALIGNING})
    store.save_transition(aligning, make_entry(TaskState.ALIGNING, TaskState.QUEUED, "dispatch"))

    journal = store.read_journal(task.id)

    assert [entry.reason for entry in journal] == ["created", "dispatch"]


def test_read_artifacts_brief_only(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    artifacts = store.read_artifacts(task.id)

    assert artifacts == TaskArtifacts(brief="# brief\n", spec=None, verdict=None)


def test_read_artifacts_reads_spec_and_latest_verdict(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    (task_dir / "spec.md").write_text("the spec\n", encoding="utf-8")
    for run_name, verdict in [("01-verify", "old"), ("02-verify", "new")]:
        (task_dir / "runs" / run_name).mkdir(parents=True)
        (task_dir / "runs" / run_name / "verdict.json").write_text(verdict, encoding="utf-8")
    (task_dir / "runs" / "03-implement").mkdir()

    artifacts = store.read_artifacts(task.id)

    assert artifacts == TaskArtifacts(brief="# brief\n", spec="the spec\n", verdict="new")


def test_load_config_missing_file_points_at_init(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="init"):
        TaskStore(tmp_path).load_config()


def test_load_config_invalid_yaml(tmp_path: Path) -> None:
    (tmp_path / "factory.yaml").write_text("key: [unclosed\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="YAML"):
        TaskStore(tmp_path).load_config()


def test_load_config_rejects_wip_review_cap_out_of_range(tmp_path: Path) -> None:
    payload = make_config().model_dump(mode="json") | {"wip_review_cap": 11}
    (tmp_path / "factory.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")

    with pytest.raises(ConfigError, match="wip_review_cap"):
        TaskStore(tmp_path).load_config()
