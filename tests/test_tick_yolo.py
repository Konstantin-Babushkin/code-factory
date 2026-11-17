import logging
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW
from fakes import FakeCodeHost
from test_tick_gates import PR_URL, journal_reasons, records_named, waiting_at_review
from tick_harness import TASK_ID, Rig, rig_for

from code_factory.models import CheckState, PrCheck, PrState
from code_factory.pipeline import resolve_pipeline
from code_factory.ports import CodeHostError
from code_factory.status import Status
from code_factory.tick import CHECKS_FAILED_FEEDBACK
from code_factory.yolo import SETTLE_TIME

GREEN = PrCheck(name="build", state=CheckState.PASSED)
RED = PrCheck(name="unit", state=CheckState.FAILED)
RED_TOO = PrCheck(name="lint", state=CheckState.FAILED)
PENDING = PrCheck(name="e2e", state=CheckState.PENDING)
SKIPPED = PrCheck(name="docs", state=CheckState.SKIPPED)


class ReadyRefused(FakeCodeHost):
    def mark_ready(self, pr_url: str) -> None:
        error = CodeHostError("pr ready", f"{pr_url}: marking ready is not permitted")
        raise error


@dataclass
class OrderRecordingHost(FakeCodeHost):
    calls: list[str] = field(default_factory=list)

    def mark_ready(self, pr_url: str) -> None:
        self.calls.append("mark_ready")
        super().mark_ready(pr_url)

    def pr_checks(self, pr_url: str) -> list[PrCheck]:
        self.calls.append("pr_checks")
        return super().pr_checks(pr_url)


class MergesThenReportsAnError(FakeCodeHost):
    def merge_pr(self, pr_url: str) -> None:
        super().merge_pr(pr_url)
        error = CodeHostError("pr merge", "connection dropped after the merge")
        raise error


class MergeRefused(FakeCodeHost):
    def merge_pr(self, pr_url: str) -> None:
        error = CodeHostError("pr merge", f"{pr_url}: an approving review is required")
        raise error


class ChecksUnreadable(FakeCodeHost):
    def pr_checks(self, pr_url: str) -> list[PrCheck]:
        error = CodeHostError("pr checks", f"{pr_url}: checks endpoint is down")
        raise error


def yolo_rig_waiting_at_open_pr(tmp_path: Path, *checks: PrCheck) -> Rig:
    rig = rig_for(tmp_path)
    rig.clock.current = FIXED_NOW
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = list(checks)
    return rig


def settle(rig: Rig) -> None:
    rig.clock.current = FIXED_NOW + SETTLE_TIME


def test_the_checks_failed_note_names_the_pr_and_the_failing_checks() -> None:
    note = CHECKS_FAILED_FEEDBACK.format(pr_url=PR_URL, names="unit, lint")

    assert note == f"Checks failed on {PR_URL}: unit, lint; fix them and re-run the checks"


def test_yolo_merges_an_open_pr_whose_checks_passed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, GREEN)
    settle(rig)
    before = rig.snapshot()

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert rig.code_host.merged == [PR_URL]
    assert rig.task().status is Status.WAITING
    assert rig.snapshot() == before
    assert report.applied == []
    (merge,) = records_named(caplog, "yolo merge")
    assert (getattr(merge, "task_id", ""), getattr(merge, "pr_url", "")) == (TASK_ID, PR_URL)

    rig.tick()

    assert rig.task().status is Status.DONE
    assert journal_reasons(rig)[-1] == "pr merged"
    assert len(rig.source_control.cleaned) == 1


def test_yolo_waits_while_checks_are_pending(tmp_path: Path) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, GREEN, PENDING)
    before = rig.snapshot()

    rig.tick()

    assert rig.code_host.merged == []
    assert rig.snapshot() == before


def test_yolo_does_not_merge_a_green_pr_before_the_settle_time_and_merges_after(
    tmp_path: Path,
) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, GREEN)
    rig.clock.current = FIXED_NOW + SETTLE_TIME - timedelta(seconds=1)

    rig.tick()

    assert rig.code_host.merged == []

    rig.clock.advance(seconds=1)
    rig.tick()

    assert rig.code_host.merged == [PR_URL]


def test_yolo_merges_a_pr_without_checks_only_after_the_settle_time(tmp_path: Path) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path)
    rig.clock.current = FIXED_NOW + SETTLE_TIME - timedelta(seconds=1)
    rig.tick()

    assert rig.code_host.merged == []

    rig.clock.advance(seconds=1)
    rig.tick()

    assert rig.code_host.merged == [PR_URL]


def test_yolo_does_not_count_skipped_checks_as_evidence_before_the_settle_time(
    tmp_path: Path,
) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, SKIPPED)

    rig.tick()

    assert rig.code_host.merged == []

    settle(rig)
    rig.tick()

    assert rig.code_host.merged == [PR_URL]


def test_yolo_marks_the_pr_ready_on_every_tick_before_it_reads_checks(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.code_host = OrderRecordingHost()
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = [PENDING]

    rig.tick()
    rig.tick()

    assert rig.code_host.calls == ["mark_ready", "pr_checks", "mark_ready", "pr_checks"]
    assert rig.code_host.readied == [PR_URL, PR_URL]
    assert rig.code_host.merged == []


def test_a_ready_error_leaves_the_task_alone_and_logs_the_state_as_unavailable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.code_host = ReadyRefused()
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = [GREEN]
    settle(rig)
    before = rig.snapshot()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.snapshot() == before
    assert rig.code_host.merged == []
    assert records_named(caplog, "yolo merge failed") == []
    (warning,) = records_named(caplog, "pr state unavailable")
    assert "not permitted" in getattr(warning, "reason", "")


def test_a_task_with_no_waiting_entry_in_the_journal_is_treated_as_just_arrived(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, GREEN)
    settle(rig)
    (rig.task_dir() / "journal.jsonl").write_text("", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.code_host.merged == []
    (warning,) = records_named(caplog, "yolo settle time unknown")
    assert getattr(warning, "reason", "") == "no waiting entry in journal"
    assert (
        getattr(warning, "task_id", ""),
        getattr(warning, "stage", ""),
        getattr(warning, "attempt", None),
        getattr(warning, "pr_url", ""),
    ) == (TASK_ID, "human_review", rig.task().attempt, PR_URL)


def test_yolo_red_checks_send_the_task_back_to_implement_with_the_failing_names(
    tmp_path: Path,
) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, GREEN, RED, RED_TOO)

    report = rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts["human_review"] == 1
    assert rig.read("feedback/implement.md") == CHECKS_FAILED_FEEDBACK.format(
        pr_url=PR_URL, names="unit, lint"
    )
    assert journal_reasons(rig)[-2:] == ["pr checks failed", "stage cannot start"]
    assert next(applied.event for applied in report.applied) == "checks_failed"
    assert rig.code_host.merged == []


def test_yolo_red_checks_at_the_attempt_cap_fail_the_task(tmp_path: Path) -> None:
    rig = yolo_rig_waiting_at_open_pr(tmp_path, RED)
    rig.configure(max_attempts_per_stage=1)

    rig.tick()

    task = rig.task()
    assert task.status is Status.FAILED
    assert task.last_error is not None
    assert "unit" in task.last_error
    assert not rig.exists("feedback/implement.md")
    assert journal_reasons(rig)[-1] == "pr checks failed"


def test_without_yolo_a_pr_with_green_checks_is_never_merged(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = [GREEN]
    before = rig.snapshot()

    rig.tick()

    assert rig.code_host.merged == []
    assert rig.snapshot() == before


def test_removing_yolo_while_a_task_waits_stops_merging(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    yolo_pipeline = resolve_pipeline(rig.store.load_config().model_copy(update={"yolo": True}), ())
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN, pipeline=yolo_pipeline)
    rig.code_host.checks[PR_URL] = [GREEN]

    rig.tick()

    assert rig.code_host.merged == []
    assert rig.task().status is Status.WAITING


def test_a_replayed_merge_leaves_the_task_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.code_host = MergesThenReportsAnError()
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = [GREEN]
    settle(rig)
    before = rig.snapshot()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.snapshot() == before
    (warning,) = records_named(caplog, "yolo merge failed")
    assert "connection dropped" in getattr(warning, "reason", "")

    rig.tick()

    assert rig.task().status is Status.DONE
    assert rig.code_host.merged == [PR_URL]


def test_human_changes_requested_still_rejects_under_yolo(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.CHANGES_REQUESTED)
    rig.code_host.checks[PR_URL] = [GREEN]

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert journal_reasons(rig)[-2:] == ["pr changes requested", "stage cannot start"]
    assert rig.code_host.merged == []


def test_a_refused_merge_leaves_the_task_waiting_and_logs_the_merge_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.code_host = MergeRefused()
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    rig.code_host.checks[PR_URL] = [GREEN]
    settle(rig)
    before = rig.snapshot()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.snapshot() == before
    assert len(rig.store.read_journal(TASK_ID)) == 1
    assert records_named(caplog, "pr state unavailable") == []
    (warning,) = records_named(caplog, "yolo merge failed")
    assert "approving review is required" in getattr(warning, "reason", "")
    assert (
        getattr(warning, "task_id", ""),
        getattr(warning, "stage", ""),
        getattr(warning, "attempt", None),
        getattr(warning, "pr_url", ""),
    ) == (TASK_ID, "human_review", rig.task().attempt, PR_URL)


def test_a_checks_read_error_leaves_the_task_alone_and_logs_the_state_as_unavailable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.code_host = ChecksUnreadable()
    rig.configure(yolo=True)
    waiting_at_review(rig, PrState.OPEN, pr_state=PrState.OPEN)
    before = rig.snapshot()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.snapshot() == before
    assert records_named(caplog, "yolo merge failed") == []
    (warning,) = records_named(caplog, "pr state unavailable")
    assert "checks endpoint is down" in getattr(warning, "reason", "")
