from pathlib import Path

import pytest
from tick_harness import TASK_ID, Rig, rig_for

from code_factory import tick as tick_module
from code_factory.status import Status
from code_factory.task_store import DASHBOARD_FILE, TaskStore
from code_factory.tick import TickReport

RENDER_ERROR = "render broke"
WRITE_ERROR = "disk full"


def seeded_rig(root: Path) -> Rig:
    rig = rig_for(root)
    rig.seed("discuss")
    return rig


def fail(*_args: object) -> str:
    raise RuntimeError(RENDER_ERROR)


def fail_write(_store: TaskStore, _text: str) -> None:
    raise OSError(WRITE_ERROR)


def test_tick_writes_dashboard(tmp_path: Path) -> None:
    rig = seeded_rig(tmp_path)

    rig.tick()

    page = (rig.store.tasks_dir / DASHBOARD_FILE).read_text(encoding="utf-8")
    assert f"<td>{TASK_ID}</td>" in page
    assert f"<td>{Status.RUNNING.value}</td>" in page


def test_tick_writes_dashboard_for_empty_store(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    rig.tick()

    assert "no tasks" in (rig.store.tasks_dir / DASHBOARD_FILE).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("target", "name", "replacement"),
    [
        (tick_module, "render_dashboard", fail),
        (TaskStore, "write_dashboard", fail_write),
    ],
    ids=["render_fail", "write_fail"],
)
def test_tick_survives_dashboard_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    target: object,
    name: str,
    replacement: object,
) -> None:
    healthy = seeded_rig(tmp_path / "healthy")
    broken = seeded_rig(tmp_path / "broken")
    healthy_report = healthy.tick()
    monkeypatch.setattr(target, name, replacement)

    report = broken.tick()

    assert isinstance(report, TickReport)
    assert report.applied == healthy_report.applied
    assert not (broken.store.tasks_dir / DASHBOARD_FILE).exists()
    assert broken.snapshot() == healthy.snapshot()
    assert any(record.message == "dashboard write failed" for record in caplog.records)


def test_tick_dashboard_falls_back_when_journal_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", status=Status.WAITING)
    (rig.task_dir() / "journal.jsonl").write_bytes(b"\xff not json\n")

    rig.tick()

    page = (rig.store.tasks_dir / DASHBOARD_FILE).read_text(encoding="utf-8")
    assert f"<td>{TASK_ID}</td>" in page
    assert any(record.message == "dashboard journal unreadable" for record in caplog.records)


def test_tick_dashboard_turns_stale_after_two_tick_intervals(tmp_path: Path) -> None:
    rig = seeded_rig(tmp_path)

    rig.tick()

    page = (rig.store.tasks_dir / DASHBOARD_FILE).read_text(encoding="utf-8")
    assert 'data-stale-after="240"' in page
