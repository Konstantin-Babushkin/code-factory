import fcntl
import json
import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import FakeNotifier

from code_factory.alerts import (
    ELLIPSIS,
    MAX_DETAIL_CHARS,
    MAX_SUBJECT_CHARS,
    SAVED_ALERTS_FILE,
    Alert,
    AlertLedger,
    NoNotifier,
    SavedAlerts,
    clip,
    deliver,
    render_alert,
)
from code_factory.models import AlertsConfig
from code_factory.ports import NotifierError

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
MAX_ATTEMPTS = 5


def alert(key: str = "k1", evidence: str = "evidence", subject: str = "t-1 title") -> Alert:
    return Alert(key=key, subject=subject, evidence=evidence, task_id="t-1", stage="plan")


def ledger_in(tmp_path: Path) -> AlertLedger:
    return AlertLedger(tmp_path / "alerts.jsonl")


def ledger_records(tmp_path: Path) -> list[dict[str, object]]:
    path = tmp_path / "alerts.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_evidence_at_the_limit_renders_unchanged() -> None:
    text = "x" * MAX_DETAIL_CHARS

    assert render_alert(alert(evidence=text), ()).splitlines()[1] == f"plan: {text}"


def test_evidence_over_the_limit_is_clipped_with_an_ellipsis() -> None:
    lines = render_alert(alert(evidence="x" * (MAX_DETAIL_CHARS + 1)), ()).splitlines()

    assert lines[1] == "plan: " + "x" * (MAX_DETAIL_CHARS - 1) + ELLIPSIS


def test_a_long_subject_is_clipped() -> None:
    lines = render_alert(alert(subject="s" * (MAX_SUBJECT_CHARS + 1)), ()).splitlines()

    assert lines[0] == "s" * (MAX_SUBJECT_CHARS - 1) + ELLIPSIS


def test_clip_counts_code_points_not_bytes() -> None:
    clipped = clip("\U0001f600" * (MAX_DETAIL_CHARS + 1), MAX_DETAIL_CHARS)

    assert len(clipped) == MAX_DETAIL_CHARS
    assert clipped.endswith(ELLIPSIS)


def test_the_longest_message_stays_under_the_telegram_budget() -> None:
    longest = Alert(
        key="k",
        subject="s" * 500,
        evidence="\U0001f600" * 5000,
        task_id="t-1",
        stage="a" * 40,
        status="waiting",
    )

    text = render_alert(longest, ())

    assert len(text) < 1400
    assert len(text.encode("utf-16-le")) // 2 < 4096


def test_evidence_whitespace_collapses_to_one_line() -> None:
    lines = render_alert(alert(evidence="first\n\nsecond\tthird   fourth"), ()).splitlines()

    assert lines[1] == "plan: first second third fourth"


def test_a_task_alert_is_two_lines_with_stage_status_and_evidence() -> None:
    task_alert = Alert(
        key="k", subject="T-1 title", evidence="approve or reject", stage="plan", status="waiting"
    )

    assert render_alert(task_alert, ()).splitlines() == [
        "T-1 title",
        "plan waiting: approve or reject",
    ]


def test_a_watchdog_alert_is_two_lines_with_bare_evidence() -> None:
    plain = Alert(key="k", subject="watchdog: tick_silent", evidence="e")

    assert render_alert(plain, ()).splitlines() == ["watchdog: tick_silent", "e"]


def test_truncation_is_logged_with_lengths_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret_text = "private words " * 200
    with caplog.at_level(logging.INFO):
        deliver(
            [alert(evidence=secret_text)], FakeNotifier(), ledger_in(tmp_path), NOW, 5, secrets=()
        )

    [record] = [r for r in caplog.records if r.getMessage() == "alert truncated"]
    assert vars(record)["alert_key"] == "k1"
    assert vars(record)["original_chars"] > MAX_DETAIL_CHARS
    assert "private words" not in caplog.text


def test_a_failed_send_is_recorded_and_retried_on_the_next_run(tmp_path: Path) -> None:
    ledger = ledger_in(tmp_path)
    fake = FakeNotifier(error=NotifierError("down"))

    first = deliver([alert()], fake, ledger, NOW, MAX_ATTEMPTS, secrets=())
    second = deliver([alert()], fake, ledger, NOW, MAX_ATTEMPTS, secrets=())

    assert (first.failed, second.sent) == (1, 1)
    assert len(fake.sent) == 1
    assert [(r["is_sent"], r["attempt"]) for r in ledger_records(tmp_path)] == [
        (False, 1),
        (True, 2),
    ]


def test_a_failure_detail_is_clipped_in_the_ledger(tmp_path: Path) -> None:
    fake = FakeNotifier(error=NotifierError("e" * 1000))

    deliver([alert()], fake, ledger_in(tmp_path), NOW, MAX_ATTEMPTS, secrets=())

    [record] = ledger_records(tmp_path)
    assert len(str(record["error"])) == 300


def test_delivery_is_abandoned_after_the_attempt_budget_with_one_error_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ledger = ledger_in(tmp_path)

    with caplog.at_level(logging.INFO):
        reports = [
            deliver(
                [alert()],
                FakeNotifier(error=NotifierError("telegram down")),
                ledger,
                NOW,
                MAX_ATTEMPTS,
                secrets=(),
            )
            for _ in range(MAX_ATTEMPTS)
        ]
        after_budget = FakeNotifier()
        last = deliver([alert()], after_budget, ledger, NOW, MAX_ATTEMPTS, secrets=())

    assert [r.failed for r in reports] == [1] * MAX_ATTEMPTS
    assert (last.abandoned, last.failed, last.sent) == (1, 0, 0)
    assert after_budget.sent == []
    [abandoned] = [r for r in caplog.records if r.getMessage() == "alert delivery abandoned"]
    assert getattr(abandoned, "alert_key") == "k1"  # noqa: B009
    assert getattr(abandoned, "reason") == "telegram down"  # noqa: B009
    assert [r["attempt"] for r in ledger_records(tmp_path)] == [1, 2, 3, 4, 5]


def test_a_torn_last_ledger_line_keeps_earlier_records(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ledger = ledger_in(tmp_path)
    deliver([alert("done")], FakeNotifier(), ledger, NOW, MAX_ATTEMPTS, secrets=())
    path = tmp_path / "alerts.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + '{"key": "torn", "at"', encoding="utf-8")
    fake = FakeNotifier()

    with caplog.at_level(logging.WARNING):
        report = deliver(
            [alert("done"), alert("torn")], fake, ledger, NOW, MAX_ATTEMPTS, secrets=()
        )

    assert (report.already_sent, report.sent) == (1, 1)
    assert any(r.getMessage() == "alert ledger line skipped" for r in caplog.records)


def test_a_second_deliver_waits_for_the_ledger_lock_then_sends_nothing(tmp_path: Path) -> None:
    path = tmp_path / "alerts.jsonl"
    path.write_text("", encoding="utf-8")
    ledger = AlertLedger(path)
    fake = FakeNotifier()
    results: list[int] = []

    def run_deliver() -> None:
        results.append(deliver([alert()], fake, ledger, NOW, MAX_ATTEMPTS, secrets=()).sent)

    with path.open("a", encoding="utf-8") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        worker = threading.Thread(target=run_deliver)
        worker.start()
        time.sleep(0.2)
        assert fake.sent == []
        fcntl.flock(holder, fcntl.LOCK_UN)
    worker.join(timeout=5)

    assert results == [1]
    assert len(fake.sent) == 1
    assert deliver([alert()], fake, ledger, NOW, MAX_ATTEMPTS, secrets=()).sent == 0
    assert len(fake.sent) == 1


def test_an_undeliverable_channel_logs_each_unsent_alert_and_records_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ledger = ledger_in(tmp_path)

    with caplog.at_level(logging.INFO):
        report = deliver(
            [alert("a"), alert("b")],
            NoNotifier("telegram unavailable: x"),
            ledger,
            NOW,
            5,
            secrets=(),
        )

    assert report.undeliverable == 2
    assert not (tmp_path / "alerts.jsonl").exists()
    keys = [
        vars(r)["alert_key"] for r in caplog.records if r.getMessage() == "telegram unavailable: x"
    ]
    assert keys == ["a", "b"]


def test_no_log_or_ledger_line_holds_the_alert_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "question about hunter2-token"
    fake = FakeNotifier(error=NotifierError("telegram send failed (http 500)"))

    with caplog.at_level(logging.DEBUG):
        deliver([alert(evidence=secret)], fake, ledger_in(tmp_path), NOW, 5, secrets=())
        deliver([alert(evidence=secret)], fake, ledger_in(tmp_path), NOW, 5, secrets=())

    assert secret not in caplog.text
    assert secret not in (tmp_path / "alerts.jsonl").read_text(encoding="utf-8")


SECRET = "ghp_" + "a" * 20


def test_a_secret_in_the_evidence_is_redacted_before_sending(tmp_path: Path) -> None:
    fake = FakeNotifier()

    deliver(
        [alert(evidence=f"see {SECRET} here")],
        fake,
        ledger_in(tmp_path),
        NOW,
        MAX_ATTEMPTS,
        secrets=(SECRET,),
    )

    assert SECRET not in fake.sent[0]
    assert "see *** here" in fake.sent[0]


def test_a_secret_cut_by_the_clip_leaves_no_prefix() -> None:
    evidence = "x" * (MAX_DETAIL_CHARS - 10) + SECRET

    text = render_alert(alert(evidence=evidence), (SECRET,))

    assert SECRET[:8] not in text


def test_a_secret_in_the_subject_is_redacted() -> None:
    text = render_alert(alert(subject=f"t-1 {SECRET}"), (SECRET,))

    assert text.splitlines()[0] == "t-1 ***"


def test_redaction_is_logged_with_the_key_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        deliver(
            [alert(evidence=f"see {SECRET}")],
            FakeNotifier(),
            ledger_in(tmp_path),
            NOW,
            MAX_ATTEMPTS,
            secrets=(SECRET,),
        )

    [record] = [r for r in caplog.records if r.getMessage() == "alert redacted"]
    assert vars(record)["alert_key"] == "k1"
    assert SECRET not in caplog.text


def saved_in(tmp_path: Path) -> SavedAlerts:
    return SavedAlerts(tmp_path / SAVED_ALERTS_FILE)


def test_saved_alerts_round_trip_the_destination(tmp_path: Path) -> None:
    saved = saved_in(tmp_path)

    assert saved.save(AlertsConfig(destination="chat-1")) is True
    assert saved.load() == AlertsConfig(destination="chat-1")


def test_saving_an_unchanged_destination_leaves_the_file_untouched(tmp_path: Path) -> None:
    saved = saved_in(tmp_path)
    saved.save(AlertsConfig(destination="chat-1"))
    path = tmp_path / SAVED_ALERTS_FILE
    before = (path.read_bytes(), path.stat().st_mtime_ns)

    assert saved.save(AlertsConfig(destination="chat-1")) is False
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_a_changed_destination_is_saved_again(tmp_path: Path) -> None:
    saved = saved_in(tmp_path)
    saved.save(AlertsConfig(destination="chat-1"))

    assert saved.save(AlertsConfig(destination="chat-2")) is True
    assert saved.load() == AlertsConfig(destination="chat-2")


def test_a_corrupt_saved_destination_loads_as_none_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / SAVED_ALERTS_FILE).write_text("{not json", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        loaded = saved_in(tmp_path).load()

    assert loaded is None
    [record] = [
        r for r in caplog.records if r.getMessage() == "saved alerts destination unreadable"
    ]
    assert vars(record)["reason"]


def test_a_non_utf8_saved_destination_is_replaced_on_save(tmp_path: Path) -> None:
    (tmp_path / SAVED_ALERTS_FILE).write_bytes(b"\xff\xfe")
    saved = saved_in(tmp_path)

    assert saved.save(AlertsConfig(destination="chat-1")) is True
    assert saved.load() == AlertsConfig(destination="chat-1")


def test_a_missing_saved_destination_loads_as_none_silently(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        loaded = saved_in(tmp_path).load()

    assert loaded is None
    assert caplog.records == []


def test_clearing_reports_whether_a_file_was_removed(tmp_path: Path) -> None:
    saved = saved_in(tmp_path)

    assert saved.clear() is False

    saved.save(AlertsConfig(destination="chat-1"))

    assert saved.clear() is True
    assert not (tmp_path / SAVED_ALERTS_FILE).exists()
