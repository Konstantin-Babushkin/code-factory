import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from factories import (
    FIXED_NOW,
    init_store,
    run_cli,
    set_config_block,
    snapshot_store,
    watchdog_collaborators,
)
from fakes import FakeNotifier

from code_factory.alerts import ALERTS_LEDGER_FILE, AlertLedger, NoNotifier
from code_factory.cli import default_watchdog_collaborators
from code_factory.models import FactoryConfig
from code_factory.task_store import LAST_TICK_FILE, TaskStore
from code_factory.watchdog import Watchdog, WatchdogReport

DESTINATION = "chat-1"
SUMMARY_ONE_SENT = (
    "watchdog: 1 findings, 1 sent, 0 already sent, 0 failed, 0 abandoned, 0 undeliverable"
)


def alerting_store(tmp_path: Path) -> TaskStore:
    store = init_store(tmp_path / "tasks")
    set_config_block(store, alerts={"destination": DESTINATION})
    return store


def set_last_tick(store: TaskStore, at: datetime) -> None:
    store.write_last_tick_at(at)


def ledger_lines(store: TaskStore) -> list[dict[str, object]]:
    path = store.tasks_dir / ALERTS_LEDGER_FILE
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def watchdog_at(store: TaskStore, notifier: FakeNotifier, now: datetime = FIXED_NOW) -> Watchdog:
    return Watchdog(
        store,
        watchdog_collaborators(notifier),
        AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE),
        lambda: now,
    )


def run_at(store: TaskStore, notifier: FakeNotifier, now: datetime = FIXED_NOW) -> WatchdogReport:
    return watchdog_at(store, notifier, now).run()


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
            watchdog=default_watchdog_collaborators({}),
        )

    assert code == 0
    assert out.strip().endswith("0 abandoned, 1 undeliverable")
    unsent = [r for r in caplog.records if r.getMessage().startswith("telegram unavailable")]
    [unavailable] = unsent
    assert vars(unavailable)["alert_key"] == "tick_silent:never"
    assert snapshot_store(store.tasks_dir) == before


def test_notifier_for_reports_a_missing_token_as_no_notifier() -> None:
    config = FactoryConfig.model_validate(
        {
            "target": {"repo_url": "https://example.test/r.git"},
            "alerts": {"destination": DESTINATION},
        }
    )

    channel = default_watchdog_collaborators({}).notifier_for(config)

    assert isinstance(channel, NoNotifier)
    assert channel.reason.startswith("telegram unavailable")
