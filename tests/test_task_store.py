import json
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from factories import FIXED_NOW, make_config, make_task

from code_factory import cli
from code_factory.models import (
    DaySpend,
    GateMode,
    JournalEntry,
    Organize,
    Pipeline,
    ProducesSpec,
    StageKind,
    StageSpec,
    Task,
    ThreadOutboxEntry,
    UsagePause,
)
from code_factory.pipeline import default_pipeline, parse_pinned
from code_factory.status import Status
from code_factory.task_store import (
    DAEMON_RESTARTS_FILE,
    DAY_SPEND_FILE,
    FIXTURES_DIR,
    PIPELINE_FILE,
    THREAD_OUTBOX_DIR,
    USAGE_PAUSE_FILE,
    ConfigError,
    InvalidFileNameError,
    LockHeldError,
    PinnedTask,
    StageArtifact,
    StoreError,
    TaskArtifacts,
    TaskNotFoundError,
    TaskStore,
    TaskUnreadableError,
    UsagePauseUnreadableError,
    dump_yaml,
    read_pinned_task,
)

S = Status


def make_entry(
    to_stage: str | None,
    to_status: Status,
    from_stage: str | None,
    from_status: Status | None,
    reason: str,
) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW,
        from_stage=from_stage,
        from_status=from_status,
        to_stage=to_stage,
        to_status=to_status,
        reason=reason,
    )


def make_store(tmp_path: Path) -> TaskStore:
    store = TaskStore(tmp_path / "store")
    store.initialize(make_config())
    return store


def create_queued(store: TaskStore, pipeline: Pipeline | None = None) -> tuple[Task, Path]:
    task = make_task(S.QUEUED)
    entry = make_entry("discuss", S.QUEUED, None, None, "created")
    task_dir = store.create_task(task, "# brief\n", entry, pipeline or default_pipeline())
    return task, task_dir


def pipeline_bytes(task_dir: Path) -> bytes:
    return (task_dir / PIPELINE_FILE).read_bytes()


def test_save_transition_rewrites_task_and_appends_one_journal_line(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    running = task.model_copy(update={"status": S.RUNNING})
    store.save_transition(
        running, make_entry("discuss", S.RUNNING, "discuss", S.QUEUED, "dispatch")
    )
    held = running.model_copy(update={"status": S.HELD, "resume_status": S.RUNNING})
    store.save_transition(
        held, make_entry("discuss", S.HELD, "discuss", S.RUNNING, "operator hold")
    )

    assert store.load_tasks().tasks == [held]
    journal = store.read_journal(task.id)
    assert [entry.to_status for entry in journal] == [S.QUEUED, S.RUNNING, S.HELD]


def test_create_task_writes_the_given_pipeline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    pipeline = default_pipeline()

    _, task_dir = create_queued(store, pipeline)

    assert parse_pinned(yaml.safe_load((task_dir / PIPELINE_FILE).read_text())) == pipeline
    assert (task_dir / PIPELINE_FILE).read_text() == dump_yaml(pipeline)


def test_save_transition_never_rewrites_the_pinned_pipeline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    before = pipeline_bytes(task_dir)

    running = task.model_copy(update={"status": S.RUNNING})
    store.save_transition(
        running, make_entry("discuss", S.RUNNING, "discuss", S.QUEUED, "dispatch")
    )

    assert pipeline_bytes(task_dir) == before


def test_templates_dir_is_under_the_store(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    assert store.templates_dir == store.tasks_dir / "templates"


def test_load_pinned_returns_task_and_its_pipeline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.load_pinned(task.id) == PinnedTask(task=task, pipeline=default_pipeline())


def test_load_tasks_returns_each_tasks_pipeline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    loaded = store.load_tasks()

    assert loaded.pipelines == {task.id: default_pipeline()}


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
            task.model_copy(update={"status": S.RUNNING}),
            make_entry("discuss", S.RUNNING, "discuss", S.QUEUED, "dispatch"),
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
    running = task.model_copy(update={"status": S.RUNNING})
    with pytest.raises(OSError, match="journal full"):
        store.save_transition(
            running, make_entry("discuss", S.RUNNING, "discuss", S.QUEUED, "dispatch")
        )
    monkeypatch.undo()

    assert store.load_tasks().tasks == [running]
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


def test_daemon_lock_is_independent_of_the_tick_lock_and_refuses_a_second_holder(
    tmp_path: Path,
) -> None:
    store = make_store(tmp_path)

    with store.daemon_lock():
        with store.tick_lock():
            pass
        with pytest.raises(LockHeldError) as refused, TaskStore(store.tasks_dir).daemon_lock():
            pass
        assert refused.value.lock_path == store.tasks_dir / ".daemon.lock"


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
    payload = make_task(S.QUEUED).model_dump(mode="json") | changes
    (directory / "task.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")


def write_pipeline_yaml(directory: Path, pipeline: Pipeline | None = None) -> None:
    text = dump_yaml(pipeline or default_pipeline())
    (directory / PIPELINE_FILE).write_text(text, encoding="utf-8")


def fault_invalid_yaml(bad_dir: Path) -> None:
    (bad_dir / "task.yaml").write_text("key: [unclosed\n", encoding="utf-8")


def fault_schema_violation(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad", priority=0)
    write_pipeline_yaml(bad_dir)


def fault_missing_file(bad_dir: Path) -> None:
    assert bad_dir.is_dir()


def fault_id_mismatch(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0005", slug="bad")
    write_pipeline_yaml(bad_dir)


def fault_missing_pipeline(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad")


def fault_pipeline_invalid_yaml(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad")
    (bad_dir / PIPELINE_FILE).write_text("key: [unclosed\n", encoding="utf-8")


def fault_pipeline_fails_parse_pinned(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad")
    twice = [StageSpec(name="build", kind=StageKind.COMMAND)] * 2
    (bad_dir / PIPELINE_FILE).write_text(
        yaml.safe_dump({"stages": [s.model_dump(mode="json") for s in twice], "prompts": {}}),
        encoding="utf-8",
    )


def fault_old_state_shape(bad_dir: Path) -> None:
    payload = make_task(S.QUEUED).model_dump(mode="json", exclude={"stage", "status"})
    payload |= {"id": "T-0002", "slug": "bad", "state": "queued", "gate": "human"}
    (bad_dir / "task.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    write_pipeline_yaml(bad_dir)


def fault_stage_not_in_pipeline(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad", stage="deploy")
    write_pipeline_yaml(bad_dir)


def fault_attempts_key_not_in_pipeline(bad_dir: Path) -> None:
    write_task_yaml(bad_dir, id="T-0002", slug="bad", stage_attempts={"lint": 1})
    write_pipeline_yaml(bad_dir)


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
    pytest.param(fault_missing_pipeline, id="missing pipeline.yaml"),
    pytest.param(fault_pipeline_invalid_yaml, id="pipeline.yaml invalid yaml"),
    pytest.param(fault_pipeline_fails_parse_pinned, id="pipeline.yaml fails parse_pinned"),
    pytest.param(fault_old_state_shape, id="old state/gate task.yaml"),
    pytest.param(fault_stage_not_in_pipeline, id="stage not in pipeline.yaml"),
    pytest.param(fault_attempts_key_not_in_pipeline, id="stage_attempts key not in pipeline.yaml"),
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
        store.read_brief(task_id)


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
    running = task.model_copy(update={"status": S.RUNNING})
    store.save_transition(
        running, make_entry("discuss", S.RUNNING, "discuss", S.QUEUED, "dispatch")
    )

    journal = store.read_journal(task.id)

    assert [entry.reason for entry in journal] == ["created", "dispatch"]


def test_read_artifacts_lists_every_produced_artifact_in_pipeline_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    artifacts = store.read_artifacts(task.id, default_pipeline())

    assert artifacts.brief == "# brief\n"
    assert [(a.stage, a.name, a.text) for a in artifacts.stages] == [
        (stage.name, stage.produces.name, None)
        for stage in default_pipeline().stages
        if stage.produces is not None
    ]
    assert (artifacts.questions, artifacts.answers) == (None, None)


def test_read_artifacts_returns_written_texts_questions_and_answers(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    store.write_artifact(task.id, "spec", '{"goal": "x"}')
    store.write_artifact(task.id, "verdict", '{"goal_met": true}')
    store.write_questions(task.id, "which database?")
    store.append_answers(task.id, "## Answers", "sqlite")

    artifacts = store.read_artifacts(task.id, default_pipeline())

    texts = {a.name: a.text for a in artifacts.stages}
    assert texts["spec"] == '{"goal": "x"}'
    assert texts["verdict"] == '{"goal_met": true}'
    assert texts["plan"] is None
    assert artifacts.questions == "which database?"
    assert artifacts.answers == "\n## Answers\n\nsqlite\n"


def test_read_artifacts_follows_a_renamed_artifact_of_an_override_pipeline(
    tmp_path: Path,
) -> None:
    store = make_store(tmp_path)
    sketch = StageSpec(
        name="sketch",
        kind=StageKind.AGENT,
        prompt="discuss.md",
        produces=ProducesSpec(name="design_note"),
    )
    pipeline = Pipeline(stages=[sketch], prompts={"sketch": "x"})
    task, _ = create_queued(store, pipeline)
    store.write_artifact(task.id, "design_note", '{"goal": "x"}')
    store.write_artifact(task.id, "spec", '{"goal": "stray"}')

    artifacts = store.read_artifacts(task.id, pipeline)

    assert artifacts == TaskArtifacts(
        brief="# brief\n",
        stages=(StageArtifact(stage="sketch", name="design_note", text='{"goal": "x"}'),),
        questions=None,
        answers=None,
    )


def test_load_config_missing_file_points_at_init(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="init"):
        TaskStore(tmp_path).load_config()


def test_load_config_invalid_yaml(tmp_path: Path) -> None:
    (tmp_path / "factory.yaml").write_text("key: [unclosed\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="YAML"):
        TaskStore(tmp_path).load_config()


def test_load_config_that_is_not_utf8_is_a_config_error(tmp_path: Path) -> None:
    (tmp_path / "factory.yaml").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ConfigError) as raised:
        TaskStore(tmp_path).load_config()

    assert raised.value.detail == "not valid UTF-8"


def test_load_config_rejects_wip_review_cap_out_of_range(tmp_path: Path) -> None:
    payload = make_config().model_dump(mode="json") | {"wip_review_cap": 11}
    (tmp_path / "factory.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")

    with pytest.raises(ConfigError, match="wip_review_cap"):
        TaskStore(tmp_path).load_config()


@pytest.mark.parametrize(
    ("write_fault", "expected"),
    [
        pytest.param(fault_missing_pipeline, "cannot read pipeline.yaml", id="missing"),
        pytest.param(fault_pipeline_invalid_yaml, "pipeline.yaml is not valid YAML", id="yaml"),
        pytest.param(fault_pipeline_fails_parse_pinned, "pipeline.yaml is invalid", id="rules"),
        pytest.param(fault_old_state_shape, "state", id="old shape names state"),
        pytest.param(fault_stage_not_in_pipeline, "stage deploy not in pipeline.yaml", id="stage"),
        pytest.param(
            fault_attempts_key_not_in_pipeline, "stage lint not in pipeline.yaml", id="attempts"
        ),
    ],
)
def test_pinned_read_errors_name_the_problem(
    tmp_path: Path, write_fault: Callable[[Path], None], expected: str
) -> None:
    bad_dir = tmp_path / "T-0002-bad"
    bad_dir.mkdir()
    write_fault(bad_dir)

    with pytest.raises(TaskUnreadableError) as unreadable:
        read_pinned_task(bad_dir)

    assert expected in unreadable.value.detail


def test_load_pinned_pins_a_custom_pipeline_per_task(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    custom = Pipeline(
        stages=[
            StageSpec(name="build", kind=StageKind.AGENT, prompt="build.md"),
            StageSpec(name="ship", kind=StageKind.PUBLISH_PR, gate=GateMode.HUMAN),
        ],
        prompts={"build": "$task", "ship": "$task"},
    )
    task = make_task(S.QUEUED, stage="build")
    entry = make_entry("build", S.QUEUED, None, None, "created")
    store.create_task(task, "# brief\n", entry, custom)

    assert store.load_pinned(task.id).pipeline == custom


def test_pipeline_yaml_that_is_not_utf8_is_a_load_error(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    good, _ = create_queued(store)
    bad_dir = store.tasks_dir / "T-0002-bad"
    bad_dir.mkdir()
    write_task_yaml(bad_dir, id="T-0002", slug="bad")
    (bad_dir / PIPELINE_FILE).write_bytes(b"\xff\xfe\x00")

    loaded = store.load_tasks()

    assert loaded.tasks == [good]
    assert [error.message for error in loaded.errors] == ["pipeline.yaml is not valid UTF-8"]


def test_task_yaml_that_is_not_utf8_is_a_load_error(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    good, _ = create_queued(store)
    bad_dir = store.tasks_dir / "T-0002-bad"
    bad_dir.mkdir()
    write_pipeline_yaml(bad_dir)
    (bad_dir / "task.yaml").write_bytes(b"\xff\xfe\x00")

    loaded = store.load_tasks()

    assert loaded.tasks == [good]
    assert [error.message for error in loaded.errors] == ["task.yaml is not valid UTF-8"]


def test_create_run_dir_numbers_runs_after_the_highest_existing_one(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    first = store.create_run_dir(task.id, "discuss")
    second = store.create_run_dir(task.id, "plan")

    assert (first, second) == ("01-discuss", "02-plan")
    assert store.run_dir_path(task.id, second).is_dir()


def test_write_run_file_is_atomic_and_stays_inside_the_run_dir(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    run_dir = store.create_run_dir(task.id, "discuss")

    path = store.write_run_file(task.id, run_dir, "prompt.md", "hello")

    assert path == store.run_dir_path(task.id, run_dir) / "prompt.md"
    assert path.read_text(encoding="utf-8") == "hello"
    assert [entry.name for entry in path.parent.iterdir()] == ["prompt.md"]


def test_read_run_file_returns_the_text_or_none_when_the_file_is_absent(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    run_dir = store.create_run_dir(task.id, "discuss")
    store.write_run_file(task.id, run_dir, "prompt.md", "hello")

    assert store.read_run_file(task.id, run_dir, "prompt.md") == "hello"
    assert store.read_run_file(task.id, run_dir, "report.json") is None


def test_remove_empty_run_dir_drops_an_empty_dir_and_keeps_a_used_one(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    empty = store.create_run_dir(task.id, "discuss")
    used = store.create_run_dir(task.id, "plan")
    store.write_run_file(task.id, used, "prompt.md", "hello")

    store.remove_empty_run_dir(task.id, empty)
    store.remove_empty_run_dir(task.id, empty)

    assert not store.run_dir_path(task.id, empty).exists()
    with pytest.raises(OSError, match="not empty"):
        store.remove_empty_run_dir(task.id, used)
    assert store.read_run_file(task.id, used, "prompt.md") == "hello"


def test_save_task_rewrites_task_yaml_without_a_journal_line(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.save_task(task.model_copy(update={"thread_id": "thread-1"}))

    assert store.load_task(task.id).thread_id == "thread-1"
    assert len(store.read_journal(task.id)) == 1


def test_read_brief_returns_the_brief_text(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.read_brief(task.id) == "# brief\n"


def disk_pulled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("disk pulled")))


def test_artifact_is_replaced_on_second_write_and_unknown_name_is_none(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.write_artifact(task.id, "spec", '{"outcome":"ok"}')
    first = store.read_artifact(task.id, "spec")
    store.write_artifact(task.id, "spec", '{"outcome":"questions"}')

    assert first == '{"outcome":"ok"}'
    assert store.read_artifact(task.id, "spec") == '{"outcome":"questions"}'
    assert store.read_artifact(task.id, "plan") is None


def test_artifact_and_feedback_names_must_be_identifiers(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)

    with pytest.raises(StoreError):
        store.write_artifact(task.id, "../escape", "{}")
    with pytest.raises(StoreError):
        store.write_feedback(task.id, "Plan", "text")

    assert not (task_dir / "artifacts").exists()
    assert not (task_dir / "feedback").exists()


def test_feedback_roundtrip_and_clear_is_idempotent(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.read_feedback(task.id, "plan") == ""
    store.write_feedback(task.id, "plan", "fix the steps\n")
    written = store.read_feedback(task.id, "plan")
    store.clear_feedback(task.id, "plan")
    store.clear_feedback(task.id, "plan")

    assert written == "fix the steps\n"
    assert store.read_feedback(task.id, "plan") == ""


def test_questions_and_review_replace_their_file(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)

    store.write_questions(task.id, "Which cache?\n")
    store.write_questions(task.id, "Which store?\n")
    store.write_review(task.id, "first review")
    store.write_review(task.id, "second review")

    assert (task_dir / "questions.md").read_text(encoding="utf-8") == "Which store?\n"
    assert (task_dir / "review.md").read_text(encoding="utf-8") == "second review"


def test_append_answers_keeps_every_block_in_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)

    store.append_answers(task.id, "## Answers 2026-11-09 10:00 UTC", "Use SQLite")
    store.append_answers(task.id, "## Answers 2026-11-09 11:00 UTC", "Keep it in files")

    assert (task_dir / "answers.md").read_text(encoding="utf-8") == (
        "\n## Answers 2026-11-09 10:00 UTC\n\nUse SQLite\n"
        "\n## Answers 2026-11-09 11:00 UTC\n\nKeep it in files\n"
    )


def test_stop_flag_requests_and_clears_idempotently_without_the_tick_lock(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with store.tick_lock():
        first = store.request_stop()
        second = store.request_stop()
        is_stopped = store.is_stopped()
        cleared = store.clear_stop()
        cleared_again = store.clear_stop()

    assert (first, second, is_stopped) == (True, False, True)
    assert (cleared, cleared_again, store.is_stopped()) == (True, False, False)


def test_drain_flag_requests_and_clears_idempotently_apart_from_stop(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with store.tick_lock():
        first = store.request_drain()
        second = store.request_drain()
        is_draining = store.is_draining()
        is_stopped = store.is_stopped()
        cleared = store.clear_drain()
        cleared_again = store.clear_drain()

    assert (first, second, is_draining, is_stopped) == (True, False, True, False)
    assert (cleared, cleared_again, store.is_draining()) == (True, False, False)


def test_stop_and_last_tick_files_do_not_disturb_task_discovery(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.request_stop()
    store.write_last_tick_at(FIXED_NOW)

    assert store.load_tasks().tasks == [task]
    assert store.next_task_id() == "T-0002"


def test_last_tick_at_roundtrips_and_is_none_when_absent(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    assert store.read_last_tick_at() is None
    store.write_last_tick_at(FIXED_NOW)

    assert store.read_last_tick_at() == FIXED_NOW
    assert (store.tasks_dir / "last_tick_at").read_text(encoding="utf-8").endswith("+00:00")


def test_last_tick_at_that_is_not_a_timestamp_is_unreadable(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    (store.tasks_dir / "last_tick_at").write_text("yesterday", encoding="utf-8")

    with pytest.raises(TaskUnreadableError, match="timestamp"):
        store.read_last_tick_at()


def test_count_runs_counts_run_dirs(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.count_runs(task.id) == 0
    store.create_run_dir(task.id, "discuss")
    store.create_run_dir(task.id, "plan")

    assert store.count_runs(task.id) == 2


def test_copy_into_run_copies_bytes_exactly_and_returns_an_absolute_path(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    run_dir = store.create_run_dir(task.id, "discuss")
    source = tmp_path / "spec.bin"
    source.write_bytes(b"\xff\xfe spec \x00\r\n")

    copied = store.copy_into_run(task.id, run_dir, "spec_file-spec.bin", source)

    assert copied.is_absolute()
    assert copied == (store.run_dir_path(task.id, run_dir) / "spec_file-spec.bin").resolve()
    assert copied.read_bytes() == b"\xff\xfe spec \x00\r\n"
    assert [entry.name for entry in copied.parent.iterdir()] == ["spec_file-spec.bin"]


def test_copy_into_run_refuses_a_name_that_leaves_the_run_dir(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    run_dir = store.create_run_dir(task.id, "discuss")
    source = tmp_path / "x.md"
    source.write_text("x", encoding="utf-8")

    with pytest.raises(StoreError):
        store.copy_into_run(task.id, run_dir, "../task.yaml", source)


def test_interrupted_artifact_write_keeps_the_previous_file_and_leaves_no_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    store.write_artifact(task.id, "spec", "old")
    entries_before = set((task_dir / "artifacts").iterdir())

    disk_pulled(monkeypatch)
    with pytest.raises(OSError, match="disk pulled"):
        store.write_artifact(task.id, "spec", "new")
    monkeypatch.undo()

    assert store.read_artifact(task.id, "spec") == "old"
    assert set((task_dir / "artifacts").iterdir()) == entries_before


def test_interrupted_copy_leaves_no_file_and_no_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    run_dir = store.create_run_dir(task.id, "discuss")
    source = tmp_path / "plan.md"
    source.write_text("plan", encoding="utf-8")

    disk_pulled(monkeypatch)
    with pytest.raises(OSError, match="disk pulled"):
        store.copy_into_run(task.id, run_dir, "plan_file-plan.md", source)
    monkeypatch.undo()

    assert list(store.run_dir_path(task.id, run_dir).iterdir()) == []


def test_read_questions_returns_the_written_text_or_none(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.read_questions(task.id) is None

    store.write_questions(task.id, "which database?")

    assert store.read_questions(task.id) == "which database?"


def test_read_answers_returns_the_appended_text_or_none(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    assert store.read_answers(task.id) is None

    store.append_answers(task.id, "## Answers", "sqlite")

    assert store.read_answers(task.id) == "\n## Answers\n\nsqlite\n"


def test_day_spend_roundtrips_and_is_none_when_absent(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    spend = DaySpend(day=FIXED_NOW.date(), usd=12.5)

    assert store.read_day_spend() is None
    store.write_day_spend(spend)

    assert store.read_day_spend() == spend
    assert json.loads((store.tasks_dir / DAY_SPEND_FILE).read_text(encoding="utf-8")) == {
        "day": "2026-11-06",
        "usd": 12.5,
    }


@pytest.mark.parametrize(
    "text",
    ["not json", '{"day": "2026-11-06"}', '{"day": "2026-11-06", "usd": -1}', "[]"],
)
def test_a_malformed_day_spend_file_is_unreadable(tmp_path: Path, text: str) -> None:
    store = make_store(tmp_path)
    (store.tasks_dir / DAY_SPEND_FILE).write_text(text, encoding="utf-8")

    with pytest.raises(TaskUnreadableError, match=DAY_SPEND_FILE):
        store.read_day_spend()


def usage_pause() -> UsagePause:
    return UsagePause(
        until=FIXED_NOW + timedelta(minutes=60),
        hit_at=FIXED_NOW,
        task_id="T-0001",
        run_id="implement:1",
    )


def test_usage_pause_roundtrips_and_is_none_when_absent(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    assert store.read_usage_pause() is None
    store.write_usage_pause(usage_pause())

    assert store.read_usage_pause() == usage_pause()
    assert (store.tasks_dir / USAGE_PAUSE_FILE).is_file()


@pytest.mark.parametrize(
    "text", ["not json", '{"until": "2026-11-06T10:00:00Z"}', "[]", '{"until": "nope"}']
)
def test_a_malformed_usage_pause_is_unreadable_and_carries_its_mtime(
    tmp_path: Path, text: str
) -> None:
    store = make_store(tmp_path)
    path = store.tasks_dir / USAGE_PAUSE_FILE
    path.write_text(text, encoding="utf-8")
    os.utime(path, (FIXED_NOW.timestamp(), FIXED_NOW.timestamp()))

    with pytest.raises(UsagePauseUnreadableError, match=USAGE_PAUSE_FILE) as raised:
        store.read_usage_pause()

    assert raised.value.path == path
    assert raised.value.modified_at == FIXED_NOW


def test_clear_usage_pause_reports_whether_a_pause_was_there(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.write_usage_pause(usage_pause())

    assert store.clear_usage_pause() is True
    assert store.clear_usage_pause() is False
    assert store.read_usage_pause() is None


def test_the_usage_pause_file_does_not_disturb_task_discovery(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.write_usage_pause(usage_pause())

    assert store.load_tasks().tasks == [task]


def test_the_day_spend_file_does_not_disturb_task_discovery(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.write_day_spend(DaySpend(day=FIXED_NOW.date(), usd=1.0))

    assert store.load_tasks().tasks == [task]


def test_read_all_artifacts_returns_every_artifact_by_name_in_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    assert store.read_all_artifacts(task.id) == {}
    store.write_artifact(task.id, "verdict", "{v}")
    store.write_artifact(task.id, "spec", "{s}")
    (task_dir / "artifacts" / "notes.txt").write_text("not an artifact", encoding="utf-8")

    artifacts = store.read_all_artifacts(task.id)

    assert list(artifacts.items()) == [("spec", "{s}"), ("verdict", "{v}")]


def test_write_fixture_writes_every_file_under_the_fixtures_dir(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, task_dir = create_queued(store)
    files = {"brief.md": "b", "artifacts/spec.json": "{}", "fixture.json": "{f}"}

    target = store.write_fixture(task.id, files)

    assert target == store.tasks_dir / FIXTURES_DIR / task.id
    assert {
        str(path.relative_to(target)): path.read_text(encoding="utf-8")
        for path in target.rglob("*")
        if path.is_file()
    } == files
    assert not (task_dir / FIXTURES_DIR).exists()


def test_write_fixture_twice_replaces_the_files(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    store.write_fixture(task.id, {"brief.md": "old"})
    target = store.write_fixture(task.id, {"brief.md": "new"})

    assert (target / "brief.md").read_text(encoding="utf-8") == "new"
    assert sorted(path.name for path in target.iterdir()) == ["brief.md"]


@pytest.mark.parametrize(
    "name",
    [
        "../escape.json",
        "/etc/passwd.md",
        "brief.txt",
        "Brief.md",
        "brief",
        "fixture.json.bak",
        "a/b.json",
        "artifacts/Spec.json",
        "artifacts/a/b.json",
        "artifacts/../x.json",
        "artifacts/spec.md",
        "artifacts/.json",
        ".md",
    ],
)
def test_write_fixture_refuses_a_name_outside_the_fixture_layout_and_writes_nothing(
    tmp_path: Path, name: str
) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)

    with pytest.raises(InvalidFileNameError):
        store.write_fixture(task.id, {"brief.md": "fine", name: "x"})

    assert not (store.tasks_dir / FIXTURES_DIR).exists()


def test_write_fixture_for_an_unknown_task_writes_nothing(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with pytest.raises(TaskNotFoundError):
        store.write_fixture("T-0042", {"brief.md": "x"})

    assert not (store.tasks_dir / FIXTURES_DIR).exists()


def test_the_fixtures_dir_is_not_a_task_to_the_store_scans(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    store.write_fixture(task.id, {"brief.md": "x"})

    loaded = store.load_tasks()

    assert [t.id for t in loaded.tasks] == [task.id]
    assert loaded.errors == []
    assert store.next_task_id() == "T-0002"


def outbox_entry(
    task_id: str = "T-0001", title: str = "0001 implement · x", organize: Organize | None = None
) -> ThreadOutboxEntry:
    return ThreadOutboxEntry(task_id=task_id, thread_id="t1", title=title, organize=organize)


def test_a_queued_thread_update_is_read_back_and_dropped(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    entry = outbox_entry(organize=Organize.SETTLE)

    store.queue_thread_update(entry)

    assert store.thread_updates() == [entry]
    assert (store.tasks_dir / THREAD_OUTBOX_DIR / "T-0001.json").is_file()
    store.drop_thread_update(entry)
    assert store.thread_updates() == []


def test_dropping_a_missing_thread_update_is_a_no_op(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    store.drop_thread_update(outbox_entry())

    assert store.thread_updates() == []


def test_a_newer_update_replaces_an_older_one_for_the_same_task(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.queue_thread_update(outbox_entry(title="0001 discuss · x", organize=Organize.SETTLE))

    newer = outbox_entry(title="0001 implement · x", organize=Organize.MARK_UNREAD)
    store.queue_thread_update(newer)

    assert store.thread_updates() == [newer]


def test_a_queued_archive_stays_an_archive_when_a_later_update_is_queued(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.queue_thread_update(outbox_entry(title="0001 done · x", organize=Organize.ARCHIVE))

    store.queue_thread_update(outbox_entry(title="0001 implement · x", organize=Organize.SETTLE))

    [kept] = store.thread_updates()
    assert kept.organize is Organize.ARCHIVE
    assert kept.title == "0001 implement · x"


def session_outbox_entry() -> ThreadOutboxEntry:
    return outbox_entry(organize=Organize.ARCHIVE).model_copy(
        update={"thread_id": "mcp:9d54e1", "is_session": True}
    )


def test_a_session_entry_and_the_main_entry_of_a_task_are_kept_side_by_side(
    tmp_path: Path,
) -> None:
    store = make_store(tmp_path)
    main = outbox_entry(title="0001 implement · x", organize=Organize.SETTLE)
    session = session_outbox_entry()

    store.queue_thread_update(session)
    store.queue_thread_update(main)

    assert store.thread_updates() == [main, session]
    names = sorted(p.name for p in (store.tasks_dir / THREAD_OUTBOX_DIR).iterdir())
    assert names[0] == "T-0001.json"
    assert re.fullmatch(r"T-0001\.session-[0-9a-f]{16}\.json", names[1])
    assert len(names) == 2

    store.queue_thread_update(session)
    assert len(list((store.tasks_dir / THREAD_OUTBOX_DIR).iterdir())) == 2

    newer = main.model_copy(update={"title": "0001 rebase · x"})
    store.queue_thread_update(newer)
    assert store.thread_updates() == [newer, session]

    store.drop_thread_update(session)
    assert store.thread_updates() == [newer]
    store.drop_thread_update(newer)
    assert store.thread_updates() == []


def test_an_outbox_file_written_before_session_entries_reads_as_the_main_entry(
    tmp_path: Path,
) -> None:
    store = make_store(tmp_path)
    outbox = store.tasks_dir / THREAD_OUTBOX_DIR
    outbox.mkdir()
    legacy = {
        "task_id": "T-0001",
        "thread_id": "t1",
        "title": "0001 implement · x",
        "organize": "archive",
        "attempts": 2,
        "last_error": "T3 down",
    }
    (outbox / "T-0001.json").write_text(json.dumps(legacy), encoding="utf-8")

    [entry] = store.thread_updates()

    assert entry.is_session is False
    assert store.thread_update("T-0001") == entry


def test_saving_a_thread_update_keeps_its_attempts_and_last_error(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    entry = outbox_entry(organize=Organize.ARCHIVE)
    store.queue_thread_update(entry)

    retried = entry.model_copy(update={"attempts": 3, "last_error": "T3 down"})
    store.save_thread_update(retried)

    assert store.thread_updates() == [retried]


def test_an_unreadable_thread_update_is_skipped_with_a_warning_and_left_in_place(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    store = make_store(tmp_path)
    store.queue_thread_update(outbox_entry("T-0002"))
    broken = store.tasks_dir / THREAD_OUTBOX_DIR / "T-0001.json"
    broken.write_text("{not json", encoding="utf-8")

    assert [entry.task_id for entry in store.thread_updates()] == ["T-0002"]

    assert broken.read_text(encoding="utf-8") == "{not json"
    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_thread_updates_are_listed_in_task_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.queue_thread_update(outbox_entry("T-0010"))
    store.queue_thread_update(outbox_entry("T-0002"))

    assert [entry.task_id for entry in store.thread_updates()] == ["T-0002", "T-0010"]


def test_load_tasks_ignores_the_thread_outbox_dir(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    task, _ = create_queued(store)
    store.queue_thread_update(outbox_entry(task.id))

    loaded = store.load_tasks()

    assert loaded.tasks == [task]
    assert loaded.errors == []


def test_debt_skips_are_empty_without_a_file_and_recorded_once(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    assert store.debt_skips() == frozenset()

    store.record_debt_skip("a.md")
    store.record_debt_skip("a.md")

    assert store.debt_skips() == frozenset({"a.md"})
    assert (store.tasks_dir / "debt_skipped.txt").read_text(encoding="utf-8") == "a.md\n"


def test_daemon_restarts_are_empty_when_the_log_is_absent(tmp_path: Path) -> None:
    assert make_store(tmp_path).read_daemon_restarts() == []


def test_daemon_restarts_skip_unreadable_lines_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = make_store(tmp_path)
    (store.tasks_dir / DAEMON_RESTARTS_FILE).write_text(
        "2026-11-16T03:00:00Z exit=137\nnot a line\n2026-11-16T03:00:00 exit=1\n"
        "\n2026-11-16T04:30:00Z exit=1\n",
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        restarts = store.read_daemon_restarts()

    assert [(r.raw_at, r.exit_code) for r in restarts] == [
        ("2026-11-16T03:00:00Z", 137),
        ("2026-11-16T04:30:00Z", 1),
    ]
    assert restarts[0].at == datetime(2026, 11, 16, 3, tzinfo=UTC)
    unreadable = [r for r in caplog.records if r.message == "daemon restart line unreadable"]
    assert [r.__dict__["line"] for r in unreadable] == [2, 3]
