import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import fakes
import pytest
from factories import fake_collaborators, run_cli, snapshot_store
from tick_harness import (
    IMPLEMENTATION,
    PID,
    PLAN,
    REVIEW_ARTIFACTS,
    SPEC,
    TASK_ID,
    Rig,
    rig_for,
)

from code_factory.lifecycle import DecisionReason
from code_factory.models import ModelPrice, ThreadStatus, TokenUsage
from code_factory.ports import AgentIDEUnavailable, UsageFormatError
from code_factory.status import Status
from code_factory.tick import CostUnknownError

SECOND_TASK = "T-0002"
TOKENS_PER_DOLLAR = 1_000_000
MODEL_PRICES = {
    "m": ModelPrice(input=3.0, output=15.0, cache_write=3.75, cache_read=0.3),
}
DOLLAR_PRICES = {
    "m": ModelPrice(input=1.0, output=0.0, cache_write=0.0, cache_read=0.0),
}
TASK_BUDGET_ERROR = "task budget 15.00 USD reached"


def tokens(count: int, *, model: str = "m", message_id: str = "msg-1") -> TokenUsage:
    return TokenUsage(
        message_id=message_id,
        model=model,
        at=fakes.FAKE_NOW,
        input_tokens=count,
        output_tokens=0,
        cache_write_tokens=0,
        cache_read_tokens=0,
    )


def worth_dollars(amount: float, *, model: str = "m") -> TokenUsage:
    return tokens(round(amount * TOKENS_PER_DOLLAR), model=model)


def priced_rig(tmp_path: Path, prices: Mapping[str, ModelPrice] = DOLLAR_PRICES) -> Rig:
    rig = rig_for(tmp_path)
    rig.configure(prices=dict(prices))
    return rig


def running_discuss(rig: Rig, task_id: str = TASK_ID, **changes: object) -> Path:
    rig.seed("discuss", has_thread=False, task_id=task_id, changes=changes)
    rig.tick()
    worktree = rig.task(task_id).worktree
    assert worktree is not None
    return worktree


def log_records(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def test_a_finished_run_carries_its_cost_into_the_task_the_journal_and_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path, MODEL_PRICES)
    worktree = running_discuss(rig)
    rig.usage.by_cwd[worktree] = [tokens(1_000_000)]
    rig.write_report(SPEC)
    rig.settle_thread()

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.WAITING, 3.0)
    assert rig.store.read_journal(TASK_ID)[-1].cost_usd == 3.0
    (transition,) = [
        record
        for record in log_records(caplog, "task transition")
        if getattr(record, "reason", "") == "stage done ok"
    ]
    assert getattr(transition, "cost_usd", None) == 3.0


def test_a_failed_run_carries_its_cost_too(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig)
    rig.usage.by_cwd[worktree] = [worth_dollars(2.0)]
    rig.settle_thread(ThreadStatus.FAILED)

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.QUEUED, 2.0)
    assert rig.store.read_journal(TASK_ID)[-1].cost_usd == 2.0


def test_usage_before_the_run_was_sent_is_not_charged_to_it(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig)
    earlier = worth_dollars(5.0).model_copy(update={"at": fakes.FAKE_NOW.replace(year=2025)})
    rig.usage.by_cwd[worktree] = [earlier]
    rig.write_report(SPEC)
    rig.settle_thread()

    rig.tick()

    assert rig.task().cost_usd == 0.0


def test_a_running_task_whose_in_flight_cost_reaches_the_budget_is_cancelled_and_fails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    rig.seed(
        "verify_cmd",
        artifacts={"spec": SPEC, "plan": PLAN},
        changes={"cost_usd": 14.0},
    )
    rig.tick()
    worktree = rig.task().worktree
    assert worktree is not None
    rig.usage.by_cwd[worktree] = [worth_dollars(1.0)]

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert rig.processes.killed == [PID]
    assert (task.status, task.run, task.cost_usd) == (Status.FAILED, None, 15.0)
    assert task.last_error == TASK_BUDGET_ERROR
    assert rig.store.read_journal(TASK_ID)[-1].reason == "task budget reached"
    (record,) = log_records(caplog, "task budget reached")
    assert (getattr(record, "task_id", ""), getattr(record, "cost_usd", 0.0)) == (TASK_ID, 15.0)


NO_INTERRUPT = "agent ide has no interrupt"


def over_budget_by_a_dollar(rig: Rig, worktree: Path) -> None:
    rig.usage.by_cwd[worktree] = [worth_dollars(1.0)]


def test_a_finished_run_over_the_budget_keeps_its_result_and_the_task_then_fails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("implement", artifacts={"spec": SPEC, "plan": PLAN}, changes={"cost_usd": 14.0})
    rig.tick()
    worktree = rig.task().worktree
    assert worktree is not None
    over_budget_by_a_dollar(rig, worktree)
    rig.write_report(IMPLEMENTATION)
    rig.settle_thread()

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd, task.last_error) == (Status.FAILED, 15.0, TASK_BUDGET_ERROR)
    assert rig.artifact("implementation")["summary"] == IMPLEMENTATION["summary"]
    done, budget = rig.store.read_journal(TASK_ID)[-2:]
    assert (done.reason, done.cost_usd) == ("stage done ok", 1.0)
    assert budget.reason == "task budget reached"
    assert log_records(caplog, NO_INTERRUPT) == []


def test_a_finished_gated_run_over_the_budget_waits_at_its_gate_with_its_artifact(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig, cost_usd=14.0)
    over_budget_by_a_dollar(rig, worktree)
    rig.write_report(SPEC)
    rig.settle_thread()

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.cost_usd) == (Status.WAITING, "discuss", 15.0)
    assert rig.artifact("spec")["goal"] == SPEC["goal"]
    assert log_records(caplog, NO_INTERRUPT) == []


def test_an_errored_run_over_the_budget_is_counted_with_its_cost_before_the_task_fails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig, cost_usd=14.0)
    rig.usage.by_cwd[worktree] = [worth_dollars(0.5)]
    rig.settle_thread()
    rig.tick()
    assert rig.task().status is Status.RUNNING
    rig.usage.by_cwd[worktree] = [
        worth_dollars(0.5),
        worth_dollars(1.0).model_copy(update={"message_id": "msg-2"}),
    ]
    rig.settle_thread()

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.stage_attempts, task.last_error) == (
        Status.FAILED,
        {"discuss": 1},
        TASK_BUDGET_ERROR,
    )
    assert task.cost_usd == 15.5
    failed, budget = rig.store.read_journal(TASK_ID)[-2:]
    assert (failed.reason, failed.cost_usd) == ("run failed", 1.5)
    assert budget.reason == "task budget reached"
    assert log_records(caplog, NO_INTERRUPT) == []


def test_a_busy_agent_run_over_the_budget_is_cancelled_and_fails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig, cost_usd=14.0)
    over_budget_by_a_dollar(rig, worktree)

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.run, task.cost_usd) == (Status.FAILED, None, 15.0)
    assert task.last_error == TASK_BUDGET_ERROR
    assert len(log_records(caplog, NO_INTERRUPT)) == 1
    (record,) = log_records(caplog, "task budget reached")
    assert "budget_usd.per_task" in getattr(record, "reason", "")


def test_an_unreachable_ide_changes_nothing_for_an_over_budget_run_until_the_poll_succeeds(
    tmp_path: Path,
) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig, cost_usd=14.0)
    over_budget_by_a_dollar(rig, worktree)
    rig.ide.error = AgentIDEUnavailable("thread show", "down")
    before = rig.snapshot()

    rig.tick()

    assert rig.snapshot() == before
    assert rig.task().status is Status.RUNNING

    rig.tick()

    assert rig.task().status is Status.FAILED


def test_a_running_task_below_the_budget_keeps_running(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig, cost_usd=14.0)
    rig.usage.by_cwd[worktree] = [worth_dollars(0.5)]

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.RUNNING, 14.0)


def test_a_queued_task_over_its_budget_fails_without_a_dispatch(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("discuss", has_thread=False, changes={"cost_usd": 15.0})

    report = rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd, task.last_error) == (Status.FAILED, 15.0, TASK_BUDGET_ERROR)
    assert rig.ide.started == []
    assert [decision.reason for decision in report.decisions] == [DecisionReason.TASK_BUDGET]


@pytest.mark.parametrize(
    ("spend", "is_dispatched"),
    [
        pytest.param(100.0, False, id="at the daily budget -> skipped"),
        pytest.param(99.99, True, id="below the daily budget -> dispatched"),
    ],
)
def test_a_day_at_the_budget_skips_every_dispatch_and_running_work_continues(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, spend: float, is_dispatched: bool
) -> None:
    rig = priced_rig(tmp_path)
    running_discuss(rig)
    rig.write_report(SPEC)
    rig.settle_thread()
    rig.seed("discuss", has_thread=False, task_id=SECOND_TASK)
    rig.usage.extra = [worth_dollars(spend)]

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert rig.task().status is Status.WAITING
    queued = {decision.task_id: decision for decision in report.decisions}[SECOND_TASK]
    assert (rig.task(SECOND_TASK).status is Status.RUNNING) is is_dispatched
    assert (queued.reason is DecisionReason.DAILY_BUDGET) is not is_dispatched
    assert len(log_records(caplog, "daily budget reached")) == (0 if is_dispatched else 1)


def test_the_daily_budget_log_names_the_spend(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.usage.extra = [worth_dollars(100.0)]

    with caplog.at_level(logging.INFO):
        rig.tick()

    (record,) = log_records(caplog, "daily budget reached")
    assert getattr(record, "cost_usd", 0.0) == 100.0
    assert rig.task().status is Status.QUEUED


@pytest.mark.parametrize(
    "scripted",
    [
        pytest.param("day", id="unpriced model in the day usage"),
        pytest.param("run", id="unpriced model in a running task's usage"),
    ],
)
def test_a_model_without_a_price_refuses_the_tick_and_changes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, scripted: str
) -> None:
    rig = priced_rig(tmp_path)
    worktree = running_discuss(rig)
    rig.write_report(SPEC)
    rig.settle_thread()
    unpriced = worth_dollars(1.0, model="x")
    if scripted == "day":
        rig.usage.extra = [unpriced]
    else:
        rig.usage.by_cwd[worktree] = [unpriced]
    before = rig.snapshot()
    rig.clock.advance(minutes=1)

    with caplog.at_level(logging.INFO), pytest.raises(CostUnknownError, match=r"model\(s\): x"):
        rig.tick()

    assert rig.snapshot() == before
    assert rig.store.read_last_tick_at() == fakes.FAKE_NOW
    (record,) = log_records(caplog, "tick refused")
    assert record.levelno == logging.ERROR
    assert "x" in getattr(record, "reason", "")


def test_the_cli_names_the_unpriced_model_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = priced_rig(tmp_path)
    running_discuss(rig)
    rig.usage.extra = [worth_dollars(1.0, model="x").model_copy(update={"at": datetime.now(UTC)})]
    before = snapshot_store(rig.store.tasks_dir)

    code, _, err = run_cli(
        capsys,
        "--tasks-dir",
        str(rig.store.tasks_dir),
        "tick",
        collaborators=fake_collaborators(rig.ide, usage=rig.usage),
    )

    assert code == 1
    assert "code-factory: no price in factory.yaml prices for model(s): x" in err
    assert snapshot_store(rig.store.tasks_dir) == before


def test_unreadable_usage_refuses_the_tick_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = priced_rig(tmp_path)
    running_discuss(rig)
    rig.usage.error = UsageFormatError("session.jsonl line 3 is not JSON")
    before = snapshot_store(rig.store.tasks_dir)

    code, _, err = run_cli(
        capsys,
        "--tasks-dir",
        str(rig.store.tasks_dir),
        "tick",
        collaborators=fake_collaborators(rig.ide, usage=rig.usage),
    )

    assert code == 1
    assert "usage data unreadable: session.jsonl line 3 is not JSON" in err
    assert snapshot_store(rig.store.tasks_dir) == before


def test_a_publish_run_costs_nothing_and_reads_no_usage_for_its_task(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("review", artifacts=REVIEW_ARTIFACTS)
    rig.tick()
    assert rig.task().status is Status.RUNNING

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.WAITING, 0.0)
    assert rig.usage.asked_cwds == []
