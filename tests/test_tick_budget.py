import json
import logging
import os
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
    VERDICT,
    Rig,
    rig_for,
)

from code_factory.clients.claude_usage import ClaudeUsageReader
from code_factory.lifecycle import DecisionReason
from code_factory.models import (
    BudgetConfig,
    DaySpend,
    ModelPrice,
    T3Config,
    ThreadStatus,
    TokenUsage,
    VerifierConfig,
)
from code_factory.ports import AgentIDEUnavailable, UsageFormatError
from code_factory.status import Status
from code_factory.tick import CostUnknownError

SECOND_TASK = "T-0002"
SECOND_THREAD = "thread-2"
CODEX_VERIFIER = VerifierConfig(provider="codex", model="gpt-5")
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
    rig.configure(prices=dict(prices), budget_usd=BudgetConfig(per_task=15.0))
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
        "run_checks",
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


def test_without_a_task_cap_any_task_spend_still_dispatches(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    rig.configure(budget_usd=BudgetConfig())
    rig.seed("discuss", has_thread=False, changes={"cost_usd": 10_000.0})

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert log_records(caplog, "task budget reached") == []
    assert rig.task().status is Status.RUNNING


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
    rig.configure(budget_usd=BudgetConfig(per_day=100.0))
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
    rig.configure(budget_usd=BudgetConfig(per_day=100.0))
    rig.seed("discuss", has_thread=False)
    rig.usage.extra = [worth_dollars(100.0)]

    with caplog.at_level(logging.INFO):
        rig.tick()

    (record,) = log_records(caplog, "daily budget reached")
    assert getattr(record, "cost_usd", 0.0) == 100.0
    assert rig.task().status is Status.QUEUED


def test_without_a_daily_cap_any_spend_still_dispatches(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.usage.extra = [worth_dollars(10_000.0)]

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert log_records(caplog, "daily budget reached") == []
    assert rig.task().status is Status.RUNNING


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
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS)
    rig.tick()
    assert rig.task().status is Status.RUNNING

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.WAITING, 0.0)
    assert rig.usage.asked_cwds == []


def codex_verifier_run(tmp_path: Path) -> tuple[Rig, Path]:
    rig = priced_rig(tmp_path)
    rig.configure(t3=T3Config(provider=fakes.CLAUDE_PROVIDER, model="m"), verifier=CODEX_VERIFIER)
    artifacts = {name: body for name, body in REVIEW_ARTIFACTS.items() if name != "verdict"}
    rig.seed("ai_review", artifacts={**artifacts, "plan": PLAN})
    rig.tick()
    run = rig.task().run
    assert run is not None
    assert run.session is not None
    assert run.session.worktree is not None
    return rig, run.session.worktree


def test_a_run_on_a_provider_without_a_reader_costs_unknown_and_the_tick_goes_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig, _ = codex_verifier_run(tmp_path)
    rig.write_report(VERDICT)
    rig.ide.finish(SECOND_THREAD)

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert task.cost_usd == 0.0
    (done,) = [e for e in rig.store.read_journal(TASK_ID) if e.reason == "stage done ok"]
    assert done.cost_usd is None
    (unknown,) = log_records(caplog, "run cost unknown")
    assert unknown.levelno == logging.WARNING
    assert (
        getattr(unknown, "task_id", ""),
        getattr(unknown, "stage", ""),
        getattr(unknown, "run_id", ""),
    ) == (TASK_ID, "ai_review", "ai_review:1")
    assert getattr(unknown, "attempt", None) is not None
    assert "codex" in getattr(unknown, "reason", "")


def test_claude_tokens_in_a_codex_runs_cwd_are_not_charged_to_it(tmp_path: Path) -> None:
    rig, worktree = codex_verifier_run(tmp_path)
    rig.usage.by_cwd[worktree] = [worth_dollars(5.0)]
    rig.write_report(VERDICT)
    rig.ide.finish(SECOND_THREAD)

    rig.tick()

    assert rig.task().cost_usd == 0.0
    assert worktree not in rig.usage.asked_cwds


def test_an_unknown_run_cost_does_not_stop_a_failed_run_from_being_recorded(
    tmp_path: Path,
) -> None:
    rig, _ = codex_verifier_run(tmp_path)
    rig.ide.finish(SECOND_THREAD, ThreadStatus.FAILED)

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd, task.stage_attempts) == (
        Status.QUEUED,
        0.0,
        {"ai_review": 1},
    )
    assert rig.store.read_journal(TASK_ID)[-1].cost_usd is None


def test_a_synthetic_zero_usage_record_in_the_real_reader_lets_the_tick_run_unpriced(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    worktree = running_discuss(rig)
    recorded_at = fakes.FAKE_NOW.replace(minute=5)
    projects = tmp_path / "projects"
    transcript = projects / "encoded-cwd" / "session.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "cwd": str(worktree),
                "timestamp": recorded_at.isoformat(),
                "message": {
                    "id": "syn-1",
                    "model": "<synthetic>",
                    "role": "assistant",
                    "usage": {
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 0,
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    os.utime(transcript, (recorded_at.timestamp(), recorded_at.timestamp()))
    rig.readers = {fakes.CLAUDE_PROVIDER: ClaudeUsageReader(projects)}
    rig.write_report(SPEC)
    rig.settle_thread()

    rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.WAITING, 0.0)
    assert rig.store.read_journal(TASK_ID)[-1].cost_usd == 0.0


def test_a_malformed_foreign_usage_line_does_not_refuse_the_tick(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    running_discuss(rig)
    recorded_at = fakes.FAKE_NOW.replace(minute=5)
    projects = tmp_path / "projects"
    transcript = projects / "foreign" / "session.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "cwd": "/home/someone/other-project",
                "message": {
                    "id": "foreign-1",
                    "model": "m",
                    "role": "assistant",
                    "usage": {
                        "input_tokens": 5,
                        "output_tokens": 7,
                        "cache_creation_input_tokens": 1,
                        "cache_read_input_tokens": 2,
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    os.utime(transcript, (recorded_at.timestamp(), recorded_at.timestamp()))
    rig.readers = {fakes.CLAUDE_PROVIDER: ClaudeUsageReader(projects)}
    rig.write_report(SPEC)
    rig.settle_thread()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    task = rig.task()
    assert (task.status, task.cost_usd) == (Status.WAITING, 0.0)
    assert log_records(caplog, "tick refused") == []
    skipped = log_records(caplog, "transcript usage line skipped")
    assert {(r.__dict__["transcript"], r.__dict__["line_number"]) for r in skipped} == {
        ("session.jsonl", 1)
    }


def test_a_tick_writes_the_utc_day_and_the_spend_it_measured(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.usage.extra = [worth_dollars(7.5)]

    rig.tick()

    assert rig.store.read_day_spend() == DaySpend(day=fakes.FAKE_NOW.date(), usd=7.5)


def test_a_stopped_tick_writes_no_day_spend(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    rig.store.request_stop()

    rig.tick()

    assert rig.store.read_day_spend() is None


def test_a_tick_refused_for_an_unpriced_model_writes_no_day_spend(tmp_path: Path) -> None:
    rig = priced_rig(tmp_path)
    rig.usage.extra = [worth_dollars(1.0, model="x")]

    with pytest.raises(CostUnknownError):
        rig.tick()

    assert rig.store.read_day_spend() is None
