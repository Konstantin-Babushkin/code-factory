import json
import logging
from pathlib import Path

import pytest
import yaml
from factories import fake_collaborators, make_task, run_cli
from tick_harness import SPEC, Rig, rig_for

from code_factory import lifecycle
from code_factory.models import ThreadState
from code_factory.status import PARKED_STATUSES, Status
from code_factory.task_store import LAST_TICK_FILE, LockHeldError, TaskStore
from code_factory.tick import GsdVersionMismatchError, TickRefusedError

SECOND_TASK = "T-0002"
BROKEN_DIR = "T-0003-broken"
BROKEN_TEXT = "not: [valid"


def store_args(store: TaskStore) -> list[str]:
    return ["--tasks-dir", str(store.tasks_dir)]


def pin_gsd(store: TaskStore, version: str) -> None:
    config: dict[str, object] = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    config["gsd_version"] = version
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def break_task(rig: Rig) -> Path:
    broken = rig.store.tasks_dir / BROKEN_DIR
    broken.mkdir()
    (broken / "task.yaml").write_text(BROKEN_TEXT, encoding="utf-8")
    return broken


def records_named(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def test_stop_makes_tick_log_write_the_stamp_and_change_no_task(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.store.request_stop()
    before = rig.snapshot()

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert report.is_stopped
    assert (report.decisions, report.applied, report.errors) == ([], [], [])
    assert rig.snapshot() == before
    assert rig.store.read_last_tick_at() == rig.clock.current
    assert len(records_named(caplog, "tick stopped")) == 1


def test_stop_takes_no_lock(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.store.request_stop()

    with rig.store.tick_lock():
        report = rig.tick()

    assert report.is_stopped


def test_stop_through_the_cli_prints_the_reason_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.store.request_stop()
    before = rig.snapshot()

    code, out, _ = run_cli(capsys, *store_args(rig.store), "tick")

    assert code == 0
    assert out.strip() == "tick stopped: STOP present"
    assert rig.snapshot() == before
    assert rig.store.read_last_tick_at() is not None


def test_stop_created_during_reconcile_keeps_the_results_and_dispatches_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.tick()
    rig.write_report(SPEC)
    rig.settle_thread()
    rig.seed("discuss", has_thread=False, task_id=SECOND_TASK)
    shown = rig.ide.show

    def show_then_stop(thread_id: str) -> ThreadState:
        rig.store.request_stop()
        return shown(thread_id)

    monkeypatch.setattr(rig.ide, "show", show_then_stop)

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert rig.task().status is Status.WAITING
    assert rig.task(SECOND_TASK).status is Status.QUEUED
    assert [applied.event for applied in report.applied] == ["stage_done"]
    assert len(records_named(caplog, "dispatch skipped: STOP present")) == 1
    assert rig.store.read_last_tick_at() == rig.clock.current


def test_drain_settles_running_work_but_starts_no_new_task(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.tick()
    rig.write_report(SPEC)
    rig.settle_thread()
    rig.seed("discuss", has_thread=False, task_id=SECOND_TASK)
    rig.store.request_drain()

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert not report.is_stopped
    assert rig.task().status is Status.WAITING
    assert rig.task(SECOND_TASK).status is Status.QUEUED
    assert [applied.event for applied in report.applied] == ["stage_done"]
    assert len(records_named(caplog, "feed skipped: DRAIN present")) == 1


def test_drain_still_dispatches_a_queued_task_that_already_has_a_thread(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss")
    rig.store.request_drain()

    rig.tick()

    assert rig.task().status is Status.RUNNING


def test_undrain_lets_the_held_back_task_start(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.store.request_drain()
    rig.tick()
    assert rig.task().status is Status.QUEUED

    rig.store.clear_drain()
    rig.tick()

    assert rig.task().status is Status.RUNNING


def test_an_invalid_config_refuses_the_tick_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.store.config_path.write_text(
        "target:\n  repo_url: git@github.com:o/r.git\nwip_review_cap: 11\n", encoding="utf-8"
    )
    before = rig.snapshot()

    code, _, err = run_cli(capsys, *store_args(rig.store), "tick")

    assert code == 1
    assert "wip_review_cap" in err
    assert rig.snapshot() == before
    assert rig.store.read_last_tick_at() is None


@pytest.mark.parametrize(
    ("pinned", "installed", "expected"),
    [
        pytest.param(
            "1.20.1",
            "1.19.0",
            "gsd_version 1.20.1 is pinned but 1.19.0 is installed",
            id="pin differs from the install",
        ),
        pytest.param(
            "1.20.1",
            None,
            "gsd_version 1.20.1 is pinned but no gsd is installed",
            id="pin with no install",
        ),
    ],
)
def test_a_gsd_pin_that_does_not_match_the_install_refuses_the_tick(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    pinned: str,
    installed: str | None,
    expected: str,
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    pin_gsd(rig.store, pinned)
    before = rig.snapshot()

    code, _, err = run_cli(
        capsys,
        *store_args(rig.store),
        "tick",
        collaborators=fake_collaborators(gsd_version=lambda: installed),
    )

    assert code == 1
    assert f"code-factory: {expected}" in err
    assert rig.snapshot() == before
    assert rig.store.read_last_tick_at() is None


@pytest.mark.parametrize(
    ("pinned", "installed"),
    [
        pytest.param(None, None, id="no pin, no check"),
        pytest.param(None, "1.19.0", id="no pin, any install"),
        pytest.param("1.19.0", "1.19.0", id="pin equals the install"),
    ],
)
def test_a_tick_runs_when_there_is_no_pin_or_it_matches(
    tmp_path: Path, pinned: str | None, installed: str | None
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    if pinned is not None:
        pin_gsd(rig.store, pinned)
    rig.installed_gsd = installed

    rig.tick()

    assert rig.task().status is Status.RUNNING


def test_the_mismatch_error_is_a_tick_refusal_naming_both_versions() -> None:
    error = GsdVersionMismatchError("1.20.1", "1.19.0")

    assert isinstance(error, TickRefusedError)
    assert str(error) == "gsd_version 1.20.1 is pinned but 1.19.0 is installed"


def test_a_refused_tick_logs_an_error(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    rig = rig_for(tmp_path)
    pin_gsd(rig.store, "1.20.1")

    with caplog.at_level(logging.INFO), pytest.raises(GsdVersionMismatchError):
        rig.tick()

    (record,) = records_named(caplog, "tick refused")
    assert record.levelno == logging.ERROR
    assert "1.20.1" in getattr(record, "reason", "")


def test_an_unreadable_task_is_logged_every_tick_left_untouched_and_the_rest_run(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    broken = break_task(rig)

    with caplog.at_level(logging.INFO):
        first = rig.tick()
        rig.tick()

    assert rig.task().status is Status.RUNNING
    assert (broken / "task.yaml").read_text(encoding="utf-8") == BROKEN_TEXT
    assert [error.path.name for error in first.errors] == [BROKEN_DIR]
    records = records_named(caplog, "task unreadable")
    assert len(records) == 2
    assert all(record.levelno == logging.ERROR for record in records)
    assert getattr(records[0], "task_id", "") == "T-0003"
    assert "task.yaml" in getattr(records[0], "reason", "")


def test_status_lists_an_unreadable_task_as_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    break_task(rig)

    code, out, _ = run_cli(capsys, *store_args(rig.store), "status", "--json")
    _, text, _ = run_cli(capsys, *store_args(rig.store), "status")

    assert code == 0
    (error,) = json.loads(out)["errors"]
    assert error["status"] == "failed"
    assert error["path"].endswith(BROKEN_DIR)
    assert f"{BROKEN_DIR} load error (failed): " in text


def test_every_finished_status_is_finished_and_no_other() -> None:
    finished = {
        status
        for status in Status
        if lifecycle.is_finished(
            make_task(status, resume_status=Status.QUEUED if status in PARKED_STATUSES else None)
        )
    }

    assert finished == {Status.DONE, Status.CANCELLED}


def test_unreadable_tasks_are_reported_with_the_failed_status() -> None:
    assert lifecycle.UNREADABLE_TASK_STATUS is Status.FAILED


def test_a_tick_that_ran_writes_the_stamp_at_its_end(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.clock.advance(minutes=5)

    rig.tick()

    assert rig.store.read_last_tick_at() == rig.clock.current
    assert (rig.store.tasks_dir / LAST_TICK_FILE).read_text(encoding="utf-8").endswith("+00:00")


def test_a_tick_that_found_the_lock_held_writes_no_stamp(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    with rig.store.tick_lock(), pytest.raises(LockHeldError):
        rig.tick()

    assert rig.store.read_last_tick_at() is None
