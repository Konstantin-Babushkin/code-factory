import logging
import os
from datetime import timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW

from code_factory.models import UsagePause
from code_factory.task_store import USAGE_PAUSE_FILE, TaskStore
from code_factory.usage_pause import active_pause_until

MINUTES = 60


def make_store(tmp_path: Path) -> TaskStore:
    return TaskStore(tmp_path)


def test_a_stored_pause_is_active_until_its_end(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    until = FIXED_NOW + timedelta(minutes=30)
    store.write_usage_pause(
        UsagePause(until=until, hit_at=FIXED_NOW, task_id="T-0001", run_id="implement:1")
    )

    assert active_pause_until(store, MINUTES, FIXED_NOW) == until
    assert active_pause_until(store, MINUTES, until) is None


def test_no_pause_file_is_no_pause(tmp_path: Path) -> None:
    assert active_pause_until(make_store(tmp_path), MINUTES, FIXED_NOW) is None


def test_usage_limit_unreadable_pause_counts_active(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = make_store(tmp_path)
    path = store.tasks_dir / USAGE_PAUSE_FILE
    path.write_text("garbage", encoding="utf-8")
    os.utime(path, (FIXED_NOW.timestamp(), FIXED_NOW.timestamp()))

    with caplog.at_level(logging.ERROR):
        active = active_pause_until(store, MINUTES, FIXED_NOW + timedelta(minutes=10))
    expired = active_pause_until(store, MINUTES, FIXED_NOW + timedelta(minutes=61))

    assert active == FIXED_NOW + timedelta(minutes=60)
    assert expired is None
    logged = [r for r in caplog.records if r.getMessage() == "usage pause unreadable"]
    assert logged[0].levelno == logging.ERROR
    assert logged[0].__dict__["path"] == str(path)
    assert logged[0].__dict__["reason"]
