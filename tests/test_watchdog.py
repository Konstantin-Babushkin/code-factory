import dataclasses
import json
import logging
import os
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from factories import (
    CHECKOUT,
    FIXED_NOW,
    PLENTY_OF_DISK_MB,
    init_store,
    make_task,
    resume_for,
    run_cli,
    seed_task,
    set_config_block,
    snapshot_store,
    watchdog_collaborators,
)
from fakes import FakeAgentIDE, FakeNotifier, FakeRunnerHistory, FakeTickRunner, thread_state
from stubs import write_script

from code_factory.alerts import (
    ALERTS_LEDGER_FILE,
    SAVED_ALERTS_FILE,
    AlertLedger,
    DeliveryReport,
    NoNotifier,
    SavedAlerts,
)
from code_factory.cli import default_watchdog_collaborators, without_alert_token
from code_factory.manager import (
    DecisionRecord,
    ManagerRecord,
    ManagerVerdict,
    VerdictKind,
)
from code_factory.manager_store import DECISIONS_FILE, MANAGER_DIR, ManagerStore
from code_factory.models import (
    AlertsConfig,
    DaySpend,
    JournalEntry,
    LandedCommit,
    ManagerMode,
    MetadataFailure,
    RunLease,
    RunSession,
    Task,
    ThreadState,
    ThreadStatus,
    UsagePause,
)
from code_factory.ports import (
    AgentIDEError,
    AgentIDEUnavailable,
    SourceControlError,
    UnknownCommit,
)
from code_factory.status import Status
from code_factory.task_store import (
    DAEMON_RESTARTS_FILE,
    DAY_SPEND_FILE,
    JOURNAL_FILE,
    LAST_TICK_FILE,
    TASK_FILE,
    USAGE_PAUSE_FILE,
    TaskStore,
)
from code_factory.watchdog import TickRun, Watchdog, WatchdogCollaborators, WatchdogReport

DESTINATION = "chat-1"
SUMMARY_ONE_SENT = (
    "watchdog: 1 findings, 1 sent, 0 already sent, 0 failed, 0 abandoned, 0 undeliverable"
)


def offline(collaborators: WatchdogCollaborators) -> WatchdogCollaborators:
    return dataclasses.replace(
        collaborators, ide=FakeAgentIDE(), free_disk_mb=lambda _path: PLENTY_OF_DISK_MB
    )


def alerting_store(tmp_path: Path) -> TaskStore:
    store = init_store(tmp_path / "tasks")
    set_config_block(store, alerts={"destination": DESTINATION})
    SavedAlerts(store.tasks_dir / SAVED_ALERTS_FILE).save(AlertsConfig(destination=DESTINATION))
    return store


def set_last_tick(store: TaskStore, at: datetime) -> None:
    store.write_last_tick_at(at)


def ledger_lines(store: TaskStore) -> list[dict[str, object]]:
    path = store.tasks_dir / ALERTS_LEDGER_FILE
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def watchdog_at(
    store: TaskStore,
    notifier: FakeNotifier,
    now: datetime = FIXED_NOW,
    run_tick: FakeTickRunner | None = None,
    ide: FakeAgentIDE | None = None,
    free_disk_mb: Callable[[Path], int] = lambda _path: PLENTY_OF_DISK_MB,
) -> Watchdog:
    return Watchdog(
        store,
        watchdog_collaborators(notifier, run_tick, ide, free_disk_mb),
        AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE),
        SavedAlerts(store.tasks_dir / SAVED_ALERTS_FILE),
        lambda: now,
    )


def run_at(
    store: TaskStore,
    notifier: FakeNotifier,
    now: datetime = FIXED_NOW,
    run_tick: FakeTickRunner | None = None,
    ide: FakeAgentIDE | None = None,
    free_disk_mb: Callable[[Path], int] = lambda _path: PLENTY_OF_DISK_MB,
) -> WatchdogReport:
    return watchdog_at(store, notifier, now, run_tick, ide, free_disk_mb).run()


def test_tracer_watchdog_alerts_a_silent_tick_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, datetime.now(UTC) - timedelta(minutes=20))
    fake = FakeNotifier()
    args = ["--tasks-dir", str(store.tasks_dir), "watchdog"]

    code, out, _ = run_cli(capsys, *args, watchdog=watchdog_collaborators(fake))

    assert code == 0
    assert out.strip() == SUMMARY_ONE_SENT
    assert len(fake.sent) == 1
    assert "tick_silent" in fake.sent[0]
    assert "20 min" in fake.sent[0]
    [record] = ledger_lines(store)
    assert record["is_sent"] is True
    ledger_bytes = (store.tasks_dir / ALERTS_LEDGER_FILE).read_bytes()

    code, out, _ = run_cli(capsys, *args, watchdog=watchdog_collaborators(fake))

    assert code == 0
    assert out.strip() == (
        "watchdog: 1 findings, 0 sent, 1 already sent, 0 failed, 0 abandoned, 0 undeliverable"
    )
    assert len(fake.sent) == 1
    assert (store.tasks_dir / ALERTS_LEDGER_FILE).read_bytes() == ledger_bytes


@pytest.mark.parametrize(
    ("silent_minutes", "finding_count"),
    [(14, 0), (15, 0), (16, 1)],
)
def test_silence_is_a_finding_only_past_the_threshold(
    tmp_path: Path, silent_minutes: int, finding_count: int
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW - timedelta(minutes=silent_minutes))
    fake = FakeNotifier()

    report = run_at(store, fake)

    assert len(report.findings) == finding_count
    assert len(fake.sent) == finding_count


def test_a_configured_threshold_replaces_the_default(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    set_config_block(store, watchdog={"checks": {"tick_silent": {"threshold_minutes": 30}}})
    set_last_tick(store, FIXED_NOW - timedelta(minutes=20))

    assert run_at(store, FakeNotifier()).findings == []


def test_a_store_without_last_tick_at_alerts_once_as_never(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    fake = FakeNotifier()

    first = run_at(store, fake)
    second = run_at(store, fake)

    [finding] = first.findings
    assert finding.key == "tick_silent:never"
    assert finding.observed == "no tick has completed"
    assert len(fake.sent) == 1
    assert second.delivery.already_sent == 1


def test_a_newer_stale_tick_time_is_a_new_outage(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    fake = FakeNotifier()
    set_last_tick(store, FIXED_NOW - timedelta(minutes=40))
    run_at(store, fake)
    set_last_tick(store, FIXED_NOW - timedelta(minutes=20))

    report = run_at(store, fake)

    assert report.delivery.sent == 1
    assert len(fake.sent) == 2
    assert len(ledger_lines(store)) == 2


def test_a_fresh_tick_sends_nothing_and_writes_nothing(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    before = snapshot_store(store.tasks_dir)

    report = run_at(store, FakeNotifier())

    assert report.findings == []
    assert report.delivery.sent == 0
    assert snapshot_store(store.tasks_dir) == before


def test_without_an_alerts_block_nothing_is_sent_or_recorded_and_the_run_succeeds(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = init_store(tmp_path / "tasks")
    before = snapshot_store(store.tasks_dir)

    with caplog.at_level(logging.INFO):
        code, out, _ = run_cli(capsys, "--tasks-dir", str(store.tasks_dir), "watchdog")

    assert code == 0
    assert out.strip() == (
        "watchdog: 1 findings, 0 sent, 0 already sent, 0 failed, 0 abandoned, 1 undeliverable"
    )
    errors = [r for r in caplog.records if r.getMessage() == "alerts not configured"]
    assert [getattr(r, "alert_key", None) for r in errors] == ["tick_silent:never"]
    assert snapshot_store(store.tasks_dir) == before


def test_an_unreadable_tick_time_is_logged_and_skips_the_silence_check(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = alerting_store(tmp_path)
    (store.tasks_dir / LAST_TICK_FILE).write_text("not a time", encoding="utf-8")
    fake = FakeNotifier()

    with caplog.at_level(logging.INFO):
        report = run_at(store, fake)

    assert report.findings == []
    assert fake.sent == []
    assert any(r.getMessage() == "watchdog input unreadable" for r in caplog.records)


def test_the_run_summary_log_carries_counts_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW - timedelta(minutes=20))

    with caplog.at_level(logging.INFO):
        run_at(store, FakeNotifier())

    finished = next(r for r in caplog.records if r.getMessage() == "watchdog finished")
    counts = vars(finished)
    assert (counts["findings"], counts["sent"], counts["send_failures"]) == (1, 1, 0)
    finding = vars(next(r for r in caplog.records if r.getMessage() == "watchdog finding"))
    assert (finding["check"], finding["action"]) == ("tick_silent", "alert")


def test_a_missing_bot_token_is_undeliverable_not_a_failed_attempt(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = alerting_store(tmp_path)
    before = snapshot_store(store.tasks_dir)

    with caplog.at_level(logging.INFO):
        code, out, _ = run_cli(
            capsys,
            "--tasks-dir",
            str(store.tasks_dir),
            "watchdog",
            watchdog=offline(default_watchdog_collaborators({}, Path("/unused"))),
        )

    assert code == 0
    assert out.strip().endswith("0 abandoned, 1 undeliverable")
    unsent = [r for r in caplog.records if r.getMessage().startswith("telegram unavailable")]
    [unavailable] = unsent
    assert vars(unavailable)["alert_key"] == "tick_silent:never"
    assert snapshot_store(store.tasks_dir) == before


def test_notifier_for_reports_a_missing_token_as_no_notifier() -> None:
    channel = default_watchdog_collaborators({}, Path("/unused")).notifier_for(
        AlertsConfig(destination=DESTINATION)
    )

    assert isinstance(channel, NoNotifier)
    assert channel.reason.startswith("telegram unavailable")


def fresh_store(tmp_path: Path) -> TaskStore:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    return store


def seeded_failed(store: TaskStore, last_error: str = "agent crashed") -> Task:
    task = make_task(Status.FAILED, stage="implement", last_error=last_error)
    seed_task(store, task)
    return task


def journal_entry_at(task: Task, at: datetime) -> JournalEntry:
    return JournalEntry(
        at=at,
        from_stage=task.stage,
        from_status=Status.RUNNING,
        to_stage=task.stage,
        to_status=task.status,
        reason="test",
    )


def test_a_failed_task_alerts_once_with_its_last_error(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_failed(store)
    fake = FakeNotifier()

    first = run_at(store, fake)
    second = run_at(store, fake)

    assert (first.delivery.sent, second.delivery.sent, second.delivery.already_sent) == (1, 0, 1)
    [message] = fake.sent
    assert message.splitlines() == [
        "T-0001 Sample task",
        "implement failed: agent crashed",
    ]


def test_a_failed_retried_and_failed_again_task_alerts_twice(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    task = seeded_failed(store)
    fake = FakeNotifier()
    run_at(store, fake)

    store.save_transition(task, journal_entry_at(task, FIXED_NOW + timedelta(minutes=5)))
    run_at(store, fake, FIXED_NOW + timedelta(minutes=6))

    assert len(fake.sent) == 2


def test_a_blocked_task_alerts_with_the_questions_text(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seed_task(store, make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING))
    store.write_questions("T-0001", "Which database?\n\nPostgres or SQLite?")
    fake = FakeNotifier()

    run_at(store, fake)

    assert fake.sent[0].splitlines()[1] == "discuss blocked: Which database? Postgres or SQLite?"


def test_a_secret_in_questions_md_never_reaches_the_sent_text(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seed_task(store, make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING))
    token = "tok-" + "z" * 24
    store.write_questions("T-0001", f"Is {token} the right key?")
    fake = FakeNotifier()
    collaborators = watchdog_collaborators(fake, secrets=(token,))

    Watchdog(
        store,
        collaborators,
        AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE),
        SavedAlerts(store.tasks_dir / SAVED_ALERTS_FILE),
        lambda: FIXED_NOW,
    ).run()

    assert fake.sent
    assert all(token not in text for text in fake.sent)
    assert "Is *** the right key?" in fake.sent[0]


def test_default_collaborators_carry_env_secret_values(tmp_path: Path) -> None:
    environ = {"X_TOKEN": "tok-123456789", "PATH": "/bin"}

    assert default_watchdog_collaborators(environ, tmp_path).secrets == ("tok-123456789",)


def test_a_task_waiting_at_the_publish_gate_alerts_with_the_pr_link(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    waiting = make_task(Status.WAITING, stage="human_review").model_copy(
        update={"pr_url": "https://github.com/o/r/pull/7"}
    )
    seed_task(store, waiting)
    fake = FakeNotifier()

    run_at(store, fake)

    assert fake.sent[0].splitlines()[1] == "human_review waiting: https://github.com/o/r/pull/7"


@pytest.mark.parametrize(
    "status",
    [Status.HELD, Status.QUEUED, Status.RUNNING, Status.DONE, Status.CANCELLED],
)
def test_tasks_that_need_no_human_send_nothing(tmp_path: Path, status: Status) -> None:
    store = fresh_store(tmp_path)
    seed_task(store, make_task(status, stage="implement", resume_status=resume_for(status)))
    before = snapshot_store(store.tasks_dir)

    report = run_at(store, FakeNotifier())

    assert report.delivery == DeliveryReport()
    assert snapshot_store(store.tasks_dir) == before


def test_an_unreadable_task_alerts_once_with_its_load_message(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_failed(store)
    [task_dir] = [p for p in store.tasks_dir.iterdir() if p.name.startswith("T-0001")]
    (task_dir / TASK_FILE).write_text("status: [unclosed", encoding="utf-8")
    fake = FakeNotifier()

    run_at(store, fake)
    run_at(store, fake)

    [message] = fake.sent
    assert message.splitlines()[0] == f"{task_dir.name} unreadable"
    assert "not valid YAML" in message
    assert len(message.splitlines()) == 2


def test_an_unreadable_journal_logs_and_still_alerts_with_an_unknown_entry_time(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)
    seeded_failed(store)
    seed_task(store, make_task(Status.FAILED, task_id="T-0002", stage="plan", last_error="x"))
    [task_dir] = [p for p in store.tasks_dir.iterdir() if p.name.startswith("T-0001")]
    (task_dir / JOURNAL_FILE).write_text("garbage\n", encoding="utf-8")
    fake = FakeNotifier()

    with caplog.at_level(logging.INFO):
        report = run_at(store, fake)

    assert report.delivery.sent == 2
    [bad] = [r for r in caplog.records if r.getMessage() == "watchdog input unreadable"]
    assert vars(bad)["task_id"] == "T-0001"
    keys = [line["key"] for line in ledger_lines(store)]
    assert any(str(key).startswith("task:T-0001:implement:failed:unknown") for key in keys)


def test_a_task_alert_run_writes_only_the_ledger(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_failed(store)
    before = snapshot_store(store.tasks_dir)

    run_at(store, FakeNotifier())

    after = snapshot_store(store.tasks_dir)
    assert {name for name in after if after[name] != before.get(name)} == {ALERTS_LEDGER_FILE}


STALLED_MINUTES = 30


def running_lease(now: datetime, heartbeat_minutes_ago: int = STALLED_MINUTES) -> RunLease:
    return RunLease(
        id="run-1",
        run_dir="01-implement",
        sent_at=now - timedelta(minutes=60),
        heartbeat_at=now - timedelta(minutes=heartbeat_minutes_ago),
    )


def seeded_running(
    store: TaskStore, now: datetime, heartbeat_minutes_ago: int = STALLED_MINUTES
) -> Task:
    task = make_task(
        Status.RUNNING, stage="implement", run=running_lease(now, heartbeat_minutes_ago)
    )
    seed_task(store, task)
    return task


def run_messages(fake: FakeNotifier) -> list[str]:
    return [message for message in fake.sent if "run_stalled" in message]


def test_a_stalled_run_makes_the_watchdog_run_tick_once_and_alert_what_survived(
    tmp_path: Path,
) -> None:
    store = fresh_store(tmp_path)
    seeded_running(store, FIXED_NOW)
    fake = FakeNotifier()
    ticker = FakeTickRunner()

    report = run_at(store, fake, run_tick=ticker)

    assert len(ticker.calls) == 1
    [message] = run_messages(fake)
    assert "run stalled 30 min" in message
    assert [finding.check.value for finding in report.findings] == ["run_stalled"]


def test_a_stall_that_tick_cleared_is_not_alerted(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    task = seeded_running(store, FIXED_NOW)
    healed = task.model_copy(update={"run": running_lease(FIXED_NOW, heartbeat_minutes_ago=1)})
    ticker = FakeTickRunner(
        on_run=lambda: store.save_transition(healed, journal_entry_at(healed, FIXED_NOW))
    )
    fake = FakeNotifier()

    report = run_at(store, fake, run_tick=ticker)

    assert len(ticker.calls) == 1
    assert fake.sent == []
    assert report.findings == []


def test_a_watchdog_run_without_a_run_tick_finding_never_runs_tick(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_failed(store)
    ticker = FakeTickRunner()

    run_at(store, FakeNotifier(), run_tick=ticker)

    assert ticker.calls == []


@pytest.mark.parametrize(
    ("result", "expected_extra"),
    [
        (TickRun(1, None), {"exit_code": 1}),
        (TickRun(None, "tick timed out after 1800s"), {"reason": "tick timed out after 1800s"}),
        (
            TickRun(None, "cannot start code-factory: not found"),
            {"reason": "cannot start code-factory: not found"},
        ),
    ],
)
def test_a_tick_that_failed_is_logged_at_error_and_the_stall_is_still_alerted(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    result: TickRun,
    expected_extra: dict[str, object],
) -> None:
    store = fresh_store(tmp_path)
    seeded_running(store, FIXED_NOW)
    fake = FakeNotifier()

    with caplog.at_level(logging.INFO):
        run_at(store, fake, run_tick=FakeTickRunner(result=result))

    [failure] = [
        r
        for r in caplog.records
        if r.getMessage() == "watchdog tick finished" and r.levelno == logging.ERROR
    ]
    assert vars(failure)["action"] == "run_tick"
    for key, value in expected_extra.items():
        assert vars(failure)[key] == value
    assert len(run_messages(fake)) == 1


def test_a_successful_tick_is_logged_at_info(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)
    seeded_running(store, FIXED_NOW)

    with caplog.at_level(logging.INFO):
        run_at(store, FakeNotifier(), run_tick=FakeTickRunner())

    [done] = [r for r in caplog.records if r.getMessage() == "watchdog tick finished"]
    assert (done.levelno, vars(done)["exit_code"]) == (logging.INFO, 0)
    asked = [r for r in caplog.records if r.getMessage() == "watchdog action"]
    assert [vars(r)["action"] for r in asked] == ["run_tick"]


def test_the_stall_alert_is_sent_once_over_two_runs(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_running(store, FIXED_NOW)
    fake = FakeNotifier()

    run_at(store, fake, run_tick=FakeTickRunner())
    second = run_at(store, fake, run_tick=FakeTickRunner())

    assert len(run_messages(fake)) == 1
    assert second.delivery.already_sent == 1


def stub_tick_on_path(directory: Path) -> Path:
    directory.mkdir()
    write_script(
        directory / "code-factory",
        "\n".join(
            [
                f'printf "%s\\n" "$@" > "{directory}/argv"',
                f'printf "%s" "${{TELEGRAM_BOT_TOKEN:-none}}" > "{directory}/token"',
            ]
        ),
    )
    return directory


def test_tracer_watchdog_runs_tick_once_and_leaves_the_store_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stub_dir = stub_tick_on_path(tmp_path / "bin")
    environ = {
        "PATH": f"{stub_dir}:{os.environ['PATH']}",
        "TELEGRAM_BOT_TOKEN": "secret-token",
    }
    store = alerting_store(tmp_path)
    now = datetime.now(UTC)
    set_last_tick(store, now)
    seeded_running(store, now)
    seed_task(store, make_task(Status.FAILED, task_id="T-0002", stage="plan", last_error="boom"))
    seed_task(store, make_task(Status.WAITING, task_id="T-0003", stage="plan"))
    before = snapshot_store(store.tasks_dir)
    fake = FakeNotifier()
    collaborators = dataclasses.replace(
        offline(default_watchdog_collaborators(environ, store.tasks_dir)),
        notifier_for=lambda _c: fake,
    )

    code, _, _ = run_cli(
        capsys, "--tasks-dir", str(store.tasks_dir), "watchdog", watchdog=collaborators
    )

    assert code == 0
    assert (stub_dir / "argv").read_text(encoding="utf-8").splitlines() == [
        "--tasks-dir",
        str(store.tasks_dir),
        "tick",
    ]
    assert (stub_dir / "token").read_text(encoding="utf-8") == "none"
    assert len(run_messages(fake)) == 1
    after = snapshot_store(store.tasks_dir)
    assert {name for name in after if after[name] != before.get(name)} == {ALERTS_LEDGER_FILE}
    assert set(before) <= set(after)


def test_a_missing_tick_program_is_logged_at_error_and_the_stall_is_still_alerted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    store = alerting_store(tmp_path)
    now = datetime.now(UTC)
    set_last_tick(store, now)
    seeded_running(store, now)
    fake = FakeNotifier()
    collaborators = dataclasses.replace(
        offline(default_watchdog_collaborators({"PATH": str(empty)}, store.tasks_dir)),
        notifier_for=lambda _c: fake,
    )

    with caplog.at_level(logging.INFO):
        code, _, _ = run_cli(
            capsys, "--tasks-dir", str(store.tasks_dir), "watchdog", watchdog=collaborators
        )

    assert code == 0
    [failure] = [
        r
        for r in caplog.records
        if r.getMessage() == "watchdog tick finished" and r.levelno == logging.ERROR
    ]
    assert "cannot start" in vars(failure)["reason"]
    assert len(run_messages(fake)) == 1


def test_without_alert_token_drops_only_the_bot_token() -> None:
    assert without_alert_token({"PATH": "/bin", "TELEGRAM_BOT_TOKEN": "s", "GH_TOKEN": "g"}) == {
        "PATH": "/bin",
        "GH_TOKEN": "g",
    }


def test_a_queued_task_stuck_past_the_threshold_alerts_once_per_state_entry(
    tmp_path: Path,
) -> None:
    store = alerting_store(tmp_path)
    seed_task(store, make_task(Status.QUEUED, stage="implement"))
    later = FIXED_NOW + timedelta(minutes=241)
    set_last_tick(store, later)
    fake = FakeNotifier()

    first = run_at(store, fake, later)
    second = run_at(store, fake, later + timedelta(minutes=5))

    assert [finding.check.value for finding in first.findings] == ["stuck_in_state"]
    assert len(fake.sent) == 1
    assert "queued at implement for 241 min" in fake.sent[0]
    assert second.delivery.already_sent == 1


def test_a_task_not_yet_stuck_sends_nothing(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    seed_task(store, make_task(Status.QUEUED, stage="implement"))
    later = FIXED_NOW + timedelta(minutes=240)
    set_last_tick(store, later)

    assert run_at(store, FakeNotifier(), later).findings == []


def test_the_day_spend_file_drives_the_daily_budget_alert(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    set_config_block(store, budget_usd={"per_day": 100.0})
    store.write_day_spend(DaySpend(day=FIXED_NOW.date(), usd=100.0))
    fake = FakeNotifier()
    before = snapshot_store(store.tasks_dir)

    first = run_at(store, fake)
    second = run_at(store, fake)

    assert [finding.check.value for finding in first.findings] == ["budget_breach"]
    assert len(fake.sent) == 1
    assert "100.00 USD spent today" in fake.sent[0]
    assert second.delivery.already_sent == 1
    after = snapshot_store(store.tasks_dir)
    assert {name for name in after if after[name] != before.get(name)} == {ALERTS_LEDGER_FILE}


def test_a_malformed_day_spend_file_is_logged_and_skips_the_day_check(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)
    (store.tasks_dir / DAY_SPEND_FILE).write_text("{broken", encoding="utf-8")

    with caplog.at_level(logging.INFO):
        report = run_at(store, FakeNotifier())

    assert report.findings == []
    [unreadable] = [r for r in caplog.records if r.getMessage() == "watchdog input unreadable"]
    assert vars(unreadable)["source"] == DAY_SPEND_FILE


def test_an_active_usage_pause_file_drives_the_usage_limit_pause_alert(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    until = FIXED_NOW + timedelta(minutes=30)
    store.write_usage_pause(
        UsagePause(
            until=until,
            hit_at=until - timedelta(minutes=60),
            task_id="T-0001",
            run_id="implement:1",
        )
    )
    fake = FakeNotifier()

    first = run_at(store, fake)
    second = run_at(store, fake)

    [finding] = first.findings
    assert finding.check.value == "usage_limit_pause"
    assert finding.key == f"usage_limit_pause:{until.isoformat()}"
    assert "task T-0001" in finding.observed
    assert len(fake.sent) == 1
    assert second.delivery.already_sent == 1


def test_an_expired_usage_pause_file_gives_no_finding(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    until = FIXED_NOW - timedelta(minutes=1)
    store.write_usage_pause(
        UsagePause(
            until=until, hit_at=until - timedelta(minutes=60), task_id="T-0001", run_id="a:1"
        )
    )

    assert run_at(store, FakeNotifier()).findings == []


def test_an_unreadable_usage_pause_file_still_alerts_with_an_unknown_task(
    tmp_path: Path,
) -> None:
    store = fresh_store(tmp_path)
    path = store.tasks_dir / USAGE_PAUSE_FILE
    path.write_text("{broken", encoding="utf-8")
    modified = (FIXED_NOW - timedelta(minutes=10)).timestamp()
    os.utime(path, (modified, modified))

    [finding] = run_at(store, FakeNotifier()).findings

    assert finding.check.value == "usage_limit_pause"
    assert finding.observed == "paused until 10:50 UTC (task ?)"


THREAD = "thread-7"


def seeded_in_flight(
    store: TaskStore, now: datetime = FIXED_NOW, thread: str | None = THREAD
) -> Task:
    session = None if thread is None else RunSession(thread_id=thread, branch="cf/T-0001")
    lease = running_lease(now, heartbeat_minutes_ago=1).model_copy(update={"session": session})
    task = make_task(Status.RUNNING, stage="implement", run=lease)
    seed_task(store, task)
    return task


def check_names(report: WatchdogReport) -> list[str]:
    return [finding.check.value for finding in report.findings]


def unavailable_ide() -> FakeAgentIDE:
    return FakeAgentIDE(error=AgentIDEUnavailable("thread list", "server down"))


def test_t3_down_is_a_finding_and_no_thread_is_probed(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_in_flight(store)
    fake = FakeNotifier()

    report = run_at(store, fake, ide=unavailable_ide())

    assert check_names(report) == ["t3_unreachable"]
    assert "server down" in fake.sent[0]


def test_a_t3_outage_is_alerted_once_per_utc_day(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    fake = FakeNotifier()
    reports = []
    for hours in (0, 2, 24):
        now = FIXED_NOW + timedelta(hours=hours)
        set_last_tick(store, now)
        reports.append(run_at(store, fake, now, ide=unavailable_ide()))

    assert [report.delivery.sent for report in reports] == [1, 0, 1]
    assert reports[1].delivery.already_sent == 1
    assert len(fake.sent) == 2


def test_a_failed_token_mint_is_alerted_once_per_episode(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    fake = FakeNotifier()
    ide = FakeAgentIDE(failure=MetadataFailure(FIXED_NOW, "register failed: 500", 1))
    reports = []
    for hours in (0, 2):
        now = FIXED_NOW + timedelta(hours=hours)
        set_last_tick(store, now)
        reports.append(run_at(store, fake, now, ide=ide))

    assert [check_names(report) for report in reports] == [["t3_token"], ["t3_token"]]
    assert [report.delivery.sent for report in reports] == [1, 0]
    assert reports[1].delivery.already_sent == 1
    assert "register failed: 500" in fake.sent[0]


def test_a_new_failed_mint_episode_is_alerted_again(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    fake = FakeNotifier()
    first = FakeAgentIDE(failure=MetadataFailure(FIXED_NOW, "register failed", 1))
    later = FakeAgentIDE(
        failure=MetadataFailure(FIXED_NOW + timedelta(days=2), "pairing failed", 1)
    )

    run_at(store, fake, ide=first)
    run_at(store, fake, ide=later)

    assert len(fake.sent) == 2


def test_no_stored_mint_failure_gives_no_token_finding(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)

    report = run_at(store, FakeNotifier(), ide=FakeAgentIDE())

    assert report.findings == []


class UnreadableTokenFile(FakeAgentIDE):
    def metadata_failure(self) -> MetadataFailure | None:
        error = AgentIDEError("token file", "permission denied")
        raise error


def test_an_unreadable_token_file_is_logged_and_gives_no_finding(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)

    with caplog.at_level(logging.WARNING):
        report = run_at(store, FakeNotifier(), ide=UnreadableTokenFile())

    assert report.findings == []
    [record] = [r for r in caplog.records if r.getMessage() == "t3 token state unreadable"]
    assert "permission denied" in vars(record)["reason"]


def test_a_reachable_t3_pings_the_target_checkout_and_finds_a_known_thread(
    tmp_path: Path,
) -> None:
    store = fresh_store(tmp_path)
    seeded_in_flight(store)
    ide = FakeAgentIDE()
    ide.states[THREAD] = deque([thread_state(THREAD, ThreadStatus.BUSY, branch="cf/T-0001")])

    report = run_at(store, FakeNotifier(), ide=ide)

    assert ide.pings == [CHECKOUT]
    assert report.findings == []


def test_a_vanished_thread_of_a_run_in_flight_is_alerted_once(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_in_flight(store)
    fake = FakeNotifier()

    first = run_at(store, fake, ide=FakeAgentIDE())
    second = run_at(store, fake, ide=FakeAgentIDE())

    assert check_names(first) == ["thread_missing"]
    assert "thread thread-7 not found" in fake.sent[0]
    assert second.delivery.already_sent == 1
    assert len(fake.sent) == 1


def test_a_run_in_flight_without_a_session_uses_the_task_thread(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    task = seeded_in_flight(store, thread=None)
    store.save_transition(
        task.model_copy(update={"thread_id": "thread-task"}),
        journal_entry_at(task, FIXED_NOW),
    )

    report = run_at(store, FakeNotifier(), ide=FakeAgentIDE())

    [finding] = report.findings
    assert finding.key == "thread_missing:T-0001:thread-task"


def test_a_run_not_yet_sent_is_not_probed(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    lease = RunLease(
        id="run-1", run_dir="01-implement", session=RunSession(thread_id=THREAD, branch="b")
    )
    seed_task(store, make_task(Status.RUNNING, stage="implement", run=lease))

    assert run_at(store, FakeNotifier(), ide=FakeAgentIDE()).findings == []


def test_an_ide_that_drops_out_while_showing_threads_is_reported_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = fresh_store(tmp_path)
    seeded_in_flight(store)
    ide = FakeAgentIDE()
    dropped = AgentIDEUnavailable("thread show", "connection reset")

    def failing_show(thread_id: str) -> ThreadState:
        del thread_id
        raise dropped

    monkeypatch.setattr(ide, "show", failing_show)

    report = run_at(store, FakeNotifier(), ide=ide)

    assert check_names(report) == ["t3_unreachable"]


def test_a_plain_ide_error_on_ping_is_a_warning_and_no_finding(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)
    ide = FakeAgentIDE(error=AgentIDEError("thread list", "project not found"))

    with caplog.at_level(logging.INFO):
        report = run_at(store, FakeNotifier(), ide=ide)

    assert report.findings == []
    warned = [r for r in caplog.records if r.getMessage() == "t3 probe failed"]
    assert [r.levelno for r in warned] == [logging.WARNING]


def test_without_a_target_checkout_the_t3_probe_is_skipped_with_an_info_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)
    set_config_block(store, target={"repo_url": "git@github.com:o/r.git"})
    seeded_in_flight(store)
    ide = FakeAgentIDE()

    with caplog.at_level(logging.INFO):
        report = run_at(store, FakeNotifier(), ide=ide)

    assert ide.pings == []
    assert report.findings == []
    [skipped] = [r for r in caplog.records if r.getMessage() == "t3 probe skipped"]
    assert skipped.levelno == logging.INFO


@pytest.mark.parametrize(("free", "finding_count"), [(1023, 2), (1024, 0)])
def test_low_disk_on_the_store_and_the_checkout_is_one_finding_per_path(
    tmp_path: Path, free: int, finding_count: int
) -> None:
    store = fresh_store(tmp_path)

    report = run_at(store, FakeNotifier(), free_disk_mb=lambda _path: free)

    assert len(report.findings) == finding_count
    assert {finding.check.value for finding in report.findings} <= {"disk_low"}


def test_a_low_disk_alert_names_the_path_and_is_sent_once_per_day(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    fake = FakeNotifier()

    run_at(store, fake, free_disk_mb=lambda _path: 10)
    run_at(store, fake, free_disk_mb=lambda _path: 10)

    assert len(fake.sent) == 2
    assert any(f"10 MiB free on {store.tasks_dir}" in message for message in fake.sent)
    assert any(f"10 MiB free on {CHECKOUT}" in message for message in fake.sent)


def test_a_disk_probe_that_fails_is_logged_and_the_path_is_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = fresh_store(tmp_path)

    def probe(path: Path) -> int:
        if path == CHECKOUT:
            raise FileNotFoundError(str(path))
        return 10

    with caplog.at_level(logging.INFO):
        report = run_at(store, FakeNotifier(), free_disk_mb=probe)

    assert [finding.key.split(":")[1] for finding in report.findings] == [str(store.tasks_dir)]
    [failed] = [r for r in caplog.records if r.getMessage() == "disk probe failed"]
    assert failed.levelno == logging.ERROR
    assert vars(failed)["path"] == str(CHECKOUT)


RUNNING_SHA = "a" * 40


def runner_watchdog(
    store: TaskStore, notifier: FakeNotifier, history: FakeRunnerHistory
) -> Watchdog:
    collaborators = watchdog_collaborators(
        notifier, runner_history=history, runner_sha=lambda: RUNNING_SHA
    )
    return Watchdog(
        store,
        collaborators,
        AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE),
        SavedAlerts(store.tasks_dir / SAVED_ALERTS_FILE),
        lambda: FIXED_NOW,
    )


def stale_findings(report: WatchdogReport) -> list[str]:
    return [f.key for f in report.findings if f.check.value == "runner_stale"]


def test_runner_stale_probe_without_network_logs_and_finds_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    history = FakeRunnerHistory(error=SourceControlError("fetch", "Could not resolve host"))

    with caplog.at_level(logging.INFO):
        report = runner_watchdog(store, FakeNotifier(), history).run()

    assert stale_findings(report) == []
    assert history.calls == [(Path(CHECKOUT), RUNNING_SHA, "main")]
    [failed] = [r for r in caplog.records if r.getMessage() == "runner freshness probe failed"]
    assert "Could not resolve host" in vars(failed)["reason"]
    assert any(r.getMessage() == "watchdog finished" for r in caplog.records)


def test_runner_stale_alerts_once_per_episode(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    landed = FIXED_NOW - timedelta(minutes=180)
    history = FakeRunnerHistory(commits=[LandedCommit(sha="b" * 40, landed_at=landed)])
    notifier = FakeNotifier()

    first = runner_watchdog(store, notifier, history).run()
    second = runner_watchdog(store, notifier, history).run()

    assert stale_findings(first) == [f"runner_stale:{RUNNING_SHA}:{'b' * 40}"]
    assert stale_findings(second) == stale_findings(first)
    assert len([text for text in notifier.sent if "runner_stale" in text]) == 1


def test_runner_stale_probe_skips_a_sha_outside_the_target_repo(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    history = FakeRunnerHistory(error=UnknownCommit("cat-file", "not a commit"))

    with caplog.at_level(logging.INFO):
        report = runner_watchdog(store, FakeNotifier(), history).run()

    assert stale_findings(report) == []
    assert any(r.getMessage() == "runner freshness probe skipped" for r in caplog.records)
    assert not any(r.getMessage() == "runner freshness probe failed" for r in caplog.records)


INVALID_YAML = "target: [\n"
INVALID_SUMMARY = (
    "watchdog: factory.yaml invalid, 1 sent, 0 already sent, 0 failed, 0 abandoned, 0 undeliverable"
)


def saved_file(store: TaskStore) -> Path:
    return store.tasks_dir / SAVED_ALERTS_FILE


def test_invalid_config_cache_is_saved_from_a_valid_config(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = init_store(tmp_path / "tasks")
    set_config_block(store, alerts={"destination": DESTINATION})
    set_last_tick(store, FIXED_NOW)

    with caplog.at_level(logging.INFO):
        run_at(store, FakeNotifier())

    assert json.loads(saved_file(store).read_text(encoding="utf-8")) == {
        "destination": DESTINATION,
        "max_send_attempts": 5,
    }
    assert any(r.getMessage() == "alerts destination saved" for r in caplog.records)


def test_invalid_config_cache_is_cleared_when_alerts_are_removed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = init_store(tmp_path / "tasks")
    set_last_tick(store, FIXED_NOW)
    SavedAlerts(saved_file(store)).save(AlertsConfig(destination=DESTINATION))

    with caplog.at_level(logging.INFO):
        run_at(store, FakeNotifier())

    assert not saved_file(store).exists()
    assert any(r.getMessage() == "alerts destination cleared" for r in caplog.records)


def test_invalid_config_cache_that_cannot_be_written_is_logged_and_the_run_continues(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = init_store(tmp_path / "tasks")
    set_config_block(store, alerts={"destination": DESTINATION})
    saved_file(store).mkdir()

    with caplog.at_level(logging.ERROR):
        report = run_at(store, FakeNotifier())

    [record] = [r for r in caplog.records if r.getMessage() == "alerts destination not saved"]
    assert vars(record)["reason"]
    assert [finding.check.value for finding in report.findings] == ["tick_silent"]


def test_invalid_config_alerts_the_saved_destination_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, datetime.now(UTC))
    fake = FakeNotifier()
    destinations: list[AlertsConfig | None] = []

    def recorder(alerts: AlertsConfig | None) -> FakeNotifier:
        destinations.append(alerts)
        return fake

    collaborators = dataclasses.replace(watchdog_collaborators(fake), notifier_for=recorder)
    args = ["--tasks-dir", str(store.tasks_dir), "watchdog"]
    run_cli(capsys, *args, watchdog=collaborators)
    store.config_path.write_text(INVALID_YAML, encoding="utf-8")

    code, out, _ = run_cli(capsys, *args, watchdog=collaborators)

    assert code == 1
    assert out.strip() == INVALID_SUMMARY
    [message] = fake.sent
    assert "factory.yaml invalid" in message
    assert "not valid YAML" in message
    assert destinations[-1] == AlertsConfig(destination=DESTINATION)

    code, out, _ = run_cli(capsys, *args, watchdog=collaborators)

    assert code == 1
    assert out.strip() == (
        "watchdog: factory.yaml invalid, 0 sent, 1 already sent, 0 failed, 0 abandoned, "
        "0 undeliverable"
    )
    assert len(fake.sent) == 1


def test_invalid_config_with_a_new_error_alerts_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = alerting_store(tmp_path)
    fake = FakeNotifier()
    collaborators = watchdog_collaborators(fake)
    args = ["--tasks-dir", str(store.tasks_dir), "watchdog"]
    store.config_path.write_text(INVALID_YAML, encoding="utf-8")
    run_cli(capsys, *args, watchdog=collaborators)

    store.config_path.write_text("target: {}\n", encoding="utf-8")
    code, out, _ = run_cli(capsys, *args, watchdog=collaborators)

    assert code == 1
    assert out.strip() == INVALID_SUMMARY
    assert len(fake.sent) == 2
    assert fake.sent[0] != fake.sent[1]


def test_invalid_config_without_a_saved_destination_is_undeliverable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    store = init_store(tmp_path / "tasks")
    store.config_path.write_text(INVALID_YAML, encoding="utf-8")
    fake = FakeNotifier()

    with caplog.at_level(logging.ERROR):
        code, out, _ = run_cli(
            capsys,
            "--tasks-dir",
            str(store.tasks_dir),
            "watchdog",
            watchdog=watchdog_collaborators(fake),
        )

    assert code == 1
    assert out.strip().endswith("0 abandoned, 1 undeliverable")
    assert fake.sent == []
    [record] = [r for r in caplog.records if r.getMessage() == "watchdog config unreadable"]
    assert vars(record)["destination_source"] == "none"
    assert not saved_file(store).exists()


def test_invalid_config_runs_no_checks_and_no_tick(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    seeded_running(store, FIXED_NOW)
    store.config_path.write_text(INVALID_YAML, encoding="utf-8")
    ticker = FakeTickRunner()

    report = run_at(store, FakeNotifier(), run_tick=ticker)

    assert ticker.calls == []
    assert report.findings == []
    assert report.is_config_invalid is True


def test_a_daemon_restart_alerts_once_and_old_or_broken_lines_never(tmp_path: Path) -> None:
    store = alerting_store(tmp_path)
    set_last_tick(store, FIXED_NOW)
    recent = (FIXED_NOW - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = (FIXED_NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    (store.tasks_dir / DAEMON_RESTARTS_FILE).write_text(
        f"{recent} exit=137\n{old} exit=1\nnot a line\n", encoding="utf-8"
    )
    fake = FakeNotifier()

    first = run_at(store, fake)
    second = run_at(store, fake)

    assert len(fake.sent) == 1
    assert "daemon_restarted" in fake.sent[0]
    assert "exit code 137" in fake.sent[0]
    assert first.delivery.sent == 1
    assert second.delivery.sent == 0
    assert second.delivery.already_sent == 1
    assert [record["key"] for record in ledger_lines(store)] == [f"daemon_restarted:{recent}"]


GATE_DECISION_ID = "T-0001-plan-1"
MANAGER_GRACE_MINUTES = 30


def manager_watchdog(store: TaskStore, notifier: FakeNotifier, now: datetime) -> Watchdog:
    return Watchdog(
        store,
        watchdog_collaborators(notifier),
        AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE),
        SavedAlerts(store.tasks_dir / SAVED_ALERTS_FILE),
        lambda: now,
        manager_records=ManagerStore(store.tasks_dir, None).read_records,
    )


def store_with_gate_and_manager(tmp_path: Path, mode: ManagerMode) -> TaskStore:
    store = fresh_store(tmp_path)
    set_config_block(
        store,
        yolo=True,
        manager={"provider": "codex", "model": "gpt-5", "mode": mode.value},
    )
    gate = make_task(Status.WAITING, stage="plan").model_copy(update={"thread_id": "thread-1"})
    seed_task(store, gate)
    return store


def record_decision(store: TaskStore, kind: VerdictKind) -> None:
    verdict = ManagerVerdict(verdict=kind, reason="because", clauses=["C1"])
    record: ManagerRecord = DecisionRecord(
        kind="decision",
        decision_id=GATE_DECISION_ID,
        task_id="T-0001",
        stage="plan",
        journal_len=1,
        mode=ManagerMode.AUTONOMOUS,
        verdict=verdict,
        soul_hash="abc",
        thread_id=None,
        is_applied=False,
        forced_reason=None,
        at=FIXED_NOW,
    )
    ManagerStore(store.tasks_dir, None).append_record(record)


def run_manager_watchdog(store: TaskStore, minutes_after_entry: int) -> FakeNotifier:
    now = FIXED_NOW + timedelta(minutes=minutes_after_entry)
    set_last_tick(store, now)
    fake = FakeNotifier()
    manager_watchdog(store, fake, now).run()
    return fake


def test_task_awaiting_an_autonomous_manager_does_not_alert(tmp_path: Path) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)

    fake = run_manager_watchdog(store, minutes_after_entry=MANAGER_GRACE_MINUTES - 1)

    assert fake.sent == []


def test_escalated_task_alerts_as_needs_human(tmp_path: Path) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)
    record_decision(store, VerdictKind.ESCALATE)

    fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert len(fake.sent) == 1
    assert "plan waiting" in fake.sent[0]


def test_an_approved_decision_alone_does_not_end_the_wait(tmp_path: Path) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)
    record_decision(store, VerdictKind.APPROVE)

    fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert fake.sent == []


def test_task_awaiting_longer_than_the_grace_alerts(tmp_path: Path) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)

    fake = run_manager_watchdog(store, minutes_after_entry=MANAGER_GRACE_MINUTES + 1)

    assert len(fake.sent) == 1
    assert "plan waiting" in fake.sent[0]


def test_shadow_mode_gates_alert_as_today(tmp_path: Path) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.SHADOW)

    fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert len(fake.sent) == 1
    assert "plan waiting" in fake.sent[0]


def test_unreadable_decision_log_logs_and_alerts_as_today(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)
    log_path = store.tasks_dir / MANAGER_DIR / DECISIONS_FILE
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("not json\n", encoding="utf-8")

    with caplog.at_level(logging.INFO):
        fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert len(fake.sent) == 1
    assert [r for r in caplog.records if r.getMessage() == "watchdog input unreadable"]


def test_non_utf8_decision_log_logs_and_alerts_as_today(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = store_with_gate_and_manager(tmp_path, ManagerMode.AUTONOMOUS)
    log_path = store.tasks_dir / MANAGER_DIR / DECISIONS_FILE
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_bytes(b'{"kind": "\xff\xfe"}\n')

    with caplog.at_level(logging.INFO):
        fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert len(fake.sent) == 1
    assert [r for r in caplog.records if r.getMessage() == "watchdog input unreadable"]


def test_a_blocked_task_awaiting_an_autonomous_manager_does_not_alert(tmp_path: Path) -> None:
    store = fresh_store(tmp_path)
    set_config_block(
        store,
        yolo=True,
        manager={"provider": "codex", "model": "gpt-5", "mode": ManagerMode.AUTONOMOUS.value},
    )
    seed_task(store, make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING))
    store.write_questions("T-0001", "Which database?")

    fake = run_manager_watchdog(store, minutes_after_entry=1)

    assert fake.sent == []
