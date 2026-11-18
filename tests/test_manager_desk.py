from pathlib import Path

import pytest
from fakes import FakeAgentIDE
from test_manager_run import ManagerRig, manager_rig

from code_factory.manager_desk import (
    DESK_BRANCH,
    DESK_TASK_ID,
    DESK_TITLE,
    DeskCheckoutMissingError,
    ensure_desk_thread,
)
from code_factory.models import TargetConfig
from code_factory.pipeline import read_prompt
from code_factory.task_store import TaskStore


def desk_setup(tmp_path: Path) -> tuple[ManagerRig, FakeAgentIDE]:
    m = manager_rig(tmp_path)
    return m, m.rig.ide


def test_ensure_desk_thread_is_idempotent(tmp_path: Path) -> None:
    m, ide = desk_setup(tmp_path)
    config = m.rig.store.load_config()
    tasks_dir = m.rig.store.tasks_dir

    first = ensure_desk_thread(config, m.manager_store, ide, tasks_dir)
    second = ensure_desk_thread(config, m.manager_store, ide, tasks_dir)
    (m.manager_store.manager_dir / "desk.json").unlink()
    third = ensure_desk_thread(config, m.manager_store, ide, tasks_dir)

    assert first == second == third
    (started,) = ide.started
    assert (started.spec.title, started.spec.task_id, started.spec.branch) == (
        DESK_TITLE,
        DESK_TASK_ID,
        DESK_BRANCH,
    )
    assert started.spec.worktree_base == config.target.base_ref
    assert started.spec.agent == config.manager_agent
    assert str(tasks_dir) in started.message
    loaded = TaskStore(tasks_dir).load_tasks()
    assert DESK_TASK_ID not in [task.id for task in loaded.tasks]
    assert loaded.errors == []


def test_desk_thread_is_started_with_the_shipped_soul_starter(tmp_path: Path) -> None:
    m, ide = desk_setup(tmp_path)
    starter = read_prompt("soul_starter.md", ())
    assert starter is not None

    ensure_desk_thread(m.rig.store.load_config(), m.manager_store, ide, m.rig.store.tasks_dir)

    (started,) = ide.started
    assert starter.strip() in started.message


def test_ensure_desk_thread_needs_a_checkout(tmp_path: Path) -> None:
    m, ide = desk_setup(tmp_path)
    config = m.rig.store.load_config()
    no_checkout = config.model_copy(
        update={"target": TargetConfig(repo_url=config.target.repo_url)}
    )

    with pytest.raises(DeskCheckoutMissingError):
        ensure_desk_thread(no_checkout, m.manager_store, ide, m.rig.store.tasks_dir)

    assert ide.started == []
