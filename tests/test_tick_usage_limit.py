import logging
from datetime import timedelta
from pathlib import Path

import fakes
import pytest
from tick_harness import IMPLEMENTATION, PLAN, SPEC, TASK_ID, Rig, rig_for

from code_factory.lifecycle import DecisionReason
from code_factory.models import JournalEntry, Task, UsageLimitHit
from code_factory.status import Status

NO_INTERRUPT = "agent ide has no interrupt"
PAUSE_MINUTES = 60
HIT = UsageLimitHit(at=fakes.FAKE_NOW)


class SimulatedCrash(BaseException):
    pass


def running_implement(rig: Rig) -> Path:
    rig.seed("implement", artifacts={"spec": SPEC, "plan": PLAN})
    rig.tick()
    worktree = rig.task().worktree
    assert worktree is not None
    assert rig.task().status is Status.RUNNING
    return worktree


def log_records(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def test_usage_limit_hit_requeues_without_attempt(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    before = rig.task()
    rig.usage.hits_by_cwd[worktree] = [HIT]

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "implement", None)
    assert (task.attempt, task.stage_attempts) == (before.attempt, before.stage_attempts)
    assert task.last_error == before.last_error
    assert task.not_before == HIT.at + timedelta(minutes=PAUSE_MINUTES)
    assert rig.store.read_journal(TASK_ID)[-1].reason == "usage limit"
    assert len(log_records(caplog, NO_INTERRUPT)) == 1
    (hit_log,) = log_records(caplog, "usage limit hit")
    assert getattr(hit_log, "task_id", "") == TASK_ID
    assert not rig.exists("feedback/implement.md")


def test_usage_limit_hit_writes_pause(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    run = rig.task().run
    assert run is not None
    rig.usage.hits_by_cwd[worktree] = [HIT]

    report = rig.tick()

    pause = rig.store.read_usage_pause()
    assert pause is not None
    assert pause.until == HIT.at + timedelta(minutes=PAUSE_MINUTES)
    assert (pause.hit_at, pause.task_id, pause.run_id) == (HIT.at, TASK_ID, run.id)
    assert [(d.task_id, d.reason) for d in report.decisions] == [
        (TASK_ID, DecisionReason.USAGE_LIMIT)
    ]


def test_usage_limit_hit_with_report_applies_report(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    rig.usage.hits_by_cwd[worktree] = [HIT]
    rig.write_report(IMPLEMENTATION)
    rig.settle_thread()

    rig.tick()

    assert rig.store.read_usage_pause() is None
    assert rig.task().stage != "implement"
    assert "usage limit" not in [entry.reason for entry in rig.store.read_journal(TASK_ID)]


def test_usage_limit_hit_replay_after_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    rig.usage.hits_by_cwd[worktree] = [HIT]
    save_transition = rig.store.save_transition
    crashes = [SimulatedCrash("crash inside the requeue save")]

    def crash_once(task: Task, entry: JournalEntry) -> None:
        if crashes:
            raise crashes.pop()
        save_transition(task, entry)

    monkeypatch.setattr(rig.store, "save_transition", crash_once)

    with pytest.raises(SimulatedCrash):
        rig.tick()
    crashed_pause = rig.store.read_usage_pause()
    assert crashed_pause is not None
    assert rig.task().status is Status.RUNNING

    rig.tick()

    assert rig.task().status is Status.QUEUED
    assert rig.store.read_usage_pause() == crashed_pause
    reasons = [entry.reason for entry in rig.store.read_journal(TASK_ID)]
    assert reasons.count("usage limit") == 1


def test_usage_limit_hit_before_send_is_ignored(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    run = rig.task().run
    rig.usage.hits_by_cwd[worktree] = [UsageLimitHit(at=fakes.FAKE_NOW - timedelta(minutes=1))]

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert rig.task().status is Status.RUNNING
    assert rig.task().run == run
    assert rig.store.read_usage_pause() is None
    assert log_records(caplog, "usage limit hit") == []


def test_usage_limit_pause_blocks_dispatch_until_it_ends(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    worktree = running_implement(rig)
    rig.usage.hits_by_cwd[worktree] = [HIT]
    rig.tick()

    rig.clock.advance(minutes=PAUSE_MINUTES - 1)
    paused = rig.tick()
    rig.clock.advance(minutes=1)
    resumed = rig.tick()

    assert [d.reason for d in paused.decisions] == [DecisionReason.USAGE_LIMIT]
    assert [d.reason for d in resumed.decisions] == [DecisionReason.SLOT_FREE]
    assert rig.task().status is Status.RUNNING
