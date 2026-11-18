import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from fakes import FAKE_NOW, FakeAgentIDE
from tick_harness import (
    BRANCH,
    IMPLEMENTATION,
    PLAN,
    REVIEW_ARTIFACTS,
    SPEC,
    TASK_ID,
    THREAD,
    VERDICT,
    VERIFY_LOG,
    Rig,
    rig_for,
)

from code_factory.models import (
    BudgetConfig,
    GateMode,
    ModelPrice,
    Organize,
    Pipeline,
    PrState,
    T3Config,
    ThreadOutboxEntry,
    ThreadStatus,
    TokenUsage,
    VerifierConfig,
)
from code_factory.operations import Operations
from code_factory.pipeline import default_pipeline
from code_factory.ports import (
    AgentIDEError,
    AgentIDEUnavailable,
    ThreadMetadataUnavailable,
    ThreadNotFound,
)
from code_factory.status import Status
from code_factory.tick import TickReport

PR_URL = "https://code.example/o/r/pull/1"
TITLE = "Sample task"
SESSION_THREAD = "thread-2"
SESSION_TITLE = f"0001 ai_review session · {TITLE}"
Scenario = Callable[[Rig], TickReport]


@dataclass
class OrganizeFails(FakeAgentIDE):
    organize_error: AgentIDEError | None = None

    def organize_thread(self, thread_id: str, action: Organize) -> None:
        self.organized.append((thread_id, action))
        if self.organize_error is not None:
            raise self.organize_error


def records_named(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def pipeline_with_auto_gate() -> Pipeline:
    base = default_pipeline()
    stages = [
        s.model_copy(update={"gate": GateMode.AUTO, "gate_field": "ambiguity"})
        if s.name == "discuss"
        else s
        for s in base.stages
    ]
    return base.model_copy(update={"stages": stages})


def finish_command(rig: Rig, exit_code: int, output: str) -> None:
    run = rig.task().run
    assert run is not None
    rig.store.write_run_file(TASK_ID, run.run_dir, "verify.log", output)
    rig.store.write_run_file(TASK_ID, run.run_dir, "exit_code", f"{exit_code}\n")


def stop_dispatching(rig: Rig) -> None:
    rig.configure(
        prices={"m": ModelPrice(input=1.0, output=0.0, cache_write=0.0, cache_read=0.0)},
        budget_usd=BudgetConfig(per_day=0.01),
    )
    rig.usage.extra = [
        TokenUsage(
            message_id="spent",
            model="m",
            at=FAKE_NOW,
            input_tokens=100_000,
            output_tokens=0,
            cache_write_tokens=0,
            cache_read_tokens=0,
        )
    ]


def command_stage_finished(rig: Rig, exit_code: int) -> TickReport:
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN})
    rig.tick()
    finish_command(rig, exit_code, "output\n")
    stop_dispatching(rig)
    return rig.tick()


def stage_passed(rig: Rig) -> TickReport:
    return command_stage_finished(rig, 0)


def stage_failed(rig: Rig) -> TickReport:
    return command_stage_finished(rig, 2)


def gate_reached(rig: Rig) -> TickReport:
    rig.seed("discuss", has_thread=False, pipeline=pipeline_with_auto_gate())
    rig.tick()
    stop_dispatching(rig)
    rig.write_report({**SPEC, "ambiguity": 0.5})
    rig.settle_thread()
    return rig.tick()


def pr_merged(rig: Rig) -> TickReport:
    rig.seed("human_review", status=Status.WAITING, changes={"pr_url": PR_URL, "pr_state": None})
    rig.code_host.states[PR_URL] = deque([PrState.MERGED])
    return rig.tick()


def task_files(rig: Rig) -> dict[str, bytes]:
    return {name: body for name, body in rig.snapshot().items() if name.startswith("T-")}


def entry(
    organize: Organize | None = Organize.ARCHIVE, attempts: int = 0, task_id: str = TASK_ID
) -> ThreadOutboxEntry:
    return ThreadOutboxEntry(
        task_id=task_id,
        thread_id=THREAD,
        title=f"0001 done · {TITLE}",
        organize=organize,
        attempts=attempts,
    )


def failing_flush(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, scenario: Scenario, ide: FakeAgentIDE
) -> Rig:
    healthy = rig_for(tmp_path / "healthy")
    scenario(healthy)
    failing = rig_for(tmp_path / "failing")
    failing.ide = ide
    with caplog.at_level(logging.WARNING):
        report = scenario(failing)
    assert report.errors == []
    assert task_files(failing) == task_files(healthy)
    return failing


def failure_record(caplog: pytest.LogCaptureFixture, action: str) -> logging.LogRecord:
    failures = [
        record
        for record in records_named(caplog, "thread status update failed")
        if getattr(record, "action", "") == action
    ]
    assert failures
    record = failures[0]
    assert record.levelno == logging.WARNING
    assert getattr(record, "task_id", "") == TASK_ID
    assert getattr(record, "thread_id", "") == THREAD
    assert getattr(record, "reason", "")
    return record


def test_a_passed_stage_renames_the_thread_and_settles_it(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    stage_passed(rig)

    assert rig.ide.renamed[-1] == (THREAD, f"0001 run_e2e · {TITLE}")
    assert rig.ide.organized == [(THREAD, Organize.SETTLE)]
    assert rig.store.thread_updates() == []


def test_a_settle_is_sent_before_the_next_stage_dispatched_in_the_same_tick_replaces_it(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.configure(
        t3=T3Config(provider="claudeAgent", model="claude-opus-5-5"),
        verifier=VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5"),
    )
    rig.seed(
        "run_e2e",
        artifacts={
            "spec": SPEC,
            "plan": PLAN,
            "implementation": IMPLEMENTATION,
            "verify_log": VERIFY_LOG,
        },
        changes={"branch": BRANCH, "base_sha": "base-sha-1"},
    )
    rig.tick()

    rig.tick()

    assert rig.task().stage == "ai_review"
    assert rig.task().run is not None
    assert (THREAD, Organize.SETTLE) in rig.ide.organized
    assert rig.ide.renamed[-1] == (THREAD, f"0001 ai_review · {TITLE}")
    assert rig.store.thread_updates() == []


def test_an_archive_is_not_sent_early_when_a_plain_rename_follows(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.store.save_thread_update(entry(Organize.ARCHIVE))
    stage_passed(rig)

    assert Organize.ARCHIVE in [action for _, action in rig.ide.organized]
    assert rig.store.thread_updates() == []


def test_a_gate_marks_the_thread_unread_instead_of_settling_it(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    gate_reached(rig)

    assert rig.ide.renamed[-1] == (THREAD, f"0001 discuss · {TITLE}")
    assert rig.ide.organized == [(THREAD, Organize.MARK_UNREAD)]


def test_a_failed_stage_renames_the_thread_with_the_failure_mark_and_organizes_nothing(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)

    stage_failed(rig)

    assert rig.ide.renamed[-1] == (THREAD, f"0001 run_checks ✗ · {TITLE}")
    assert rig.ide.organized == []


def test_a_merged_pr_renames_the_thread_done_and_archives_it(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    pr_merged(rig)

    assert rig.ide.renamed[-1] == (THREAD, f"0001 done · {TITLE}")
    assert rig.ide.organized == [(THREAD, Organize.ARCHIVE)]
    assert rig.store.thread_updates() == []


def test_an_operator_cancel_queues_an_archive_and_the_next_tick_sends_it(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss")

    Operations(rig.store, rig.clock, rig.ide).cancel(TASK_ID)

    assert rig.ide.organized == []
    assert rig.store.thread_updates() == [
        entry().model_copy(update={"title": f"0001 cancelled · {TITLE}"})
    ]

    rig.tick()

    assert rig.ide.renamed == [(THREAD, f"0001 cancelled · {TITLE}")]
    assert rig.ide.organized == [(THREAD, Organize.ARCHIVE)]
    assert rig.store.thread_updates() == []


def test_a_task_without_a_thread_queues_nothing(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)

    Operations(rig.store, rig.clock, rig.ide).cancel(TASK_ID)

    assert rig.store.thread_updates() == []


def test_an_update_left_in_the_outbox_by_a_crash_is_sent_on_the_next_tick(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.store.queue_thread_update(entry(Organize.SETTLE))

    rig.tick()

    assert rig.ide.renamed == [(THREAD, f"0001 done · {TITLE}")]
    assert rig.ide.organized == [(THREAD, Organize.SETTLE)]
    assert rig.store.thread_updates() == []


def test_the_outbox_is_flushed_when_stop_appears_during_the_tick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = rig_for(tmp_path)
    rig.store.queue_thread_update(entry(Organize.SETTLE))
    calls = iter([False])
    monkeypatch.setattr(rig.store, "is_stopped", lambda: next(calls, True))

    rig.tick()

    assert rig.ide.organized == [(THREAD, Organize.SETTLE)]


def test_a_failure_to_queue_the_update_does_not_undo_the_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)

    def broken(_entry: ThreadOutboxEntry) -> None:
        error = OSError("disk full")
        raise error

    monkeypatch.setattr(rig.store, "queue_thread_update", broken)

    with caplog.at_level(logging.WARNING):
        report = stage_passed(rig)

    assert report.errors == []
    assert rig.task().stage == "run_e2e"
    assert records_named(caplog, "thread update not queued")
    assert rig.ide.organized == []


def test_an_unreadable_outbox_listing_does_not_fail_the_tick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)

    def broken() -> list[ThreadOutboxEntry]:
        error = OSError("input/output error")
        raise error

    monkeypatch.setattr(rig.store, "thread_updates", broken)

    with caplog.at_level(logging.WARNING):
        report = rig.tick()

    assert report.errors == []
    assert records_named(caplog, "thread status update failed")


def test_mcp_failure_on_rename_does_not_fail_the_tick_or_touch_the_task_files(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = FakeAgentIDE(metadata_error=AgentIDEUnavailable("thread rename", "connection refused"))

    failing = failing_flush(tmp_path, caplog, stage_passed, ide)

    assert "connection refused" in getattr(failure_record(caplog, "rename"), "reason", "")
    assert failing.store.thread_updates() == []


def test_mcp_failure_on_settle_is_not_retried_and_leaves_the_task_files_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = OrganizeFails(organize_error=AgentIDEError("thread settle", "T3 said no"))

    failing = failing_flush(tmp_path, caplog, stage_passed, ide)

    failure_record(caplog, "settle")
    assert failing.store.thread_updates() == []
    failing.tick()
    assert ide.organized == [(THREAD, Organize.SETTLE)]


def test_mcp_failure_on_mark_unread_is_not_retried_and_leaves_the_task_files_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = OrganizeFails(organize_error=AgentIDEError("thread mark_unread", "T3 said no"))

    failing = failing_flush(tmp_path, caplog, gate_reached, ide)

    failure_record(caplog, "mark_unread")
    assert failing.store.thread_updates() == []


def test_mcp_failure_on_archive_keeps_the_entry_and_leaves_the_task_files_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = FakeAgentIDE(archive_error=AgentIDEUnavailable("thread archive", "timed out"))

    failing = failing_flush(tmp_path, caplog, pr_merged, ide)

    failure_record(caplog, "archive")
    (kept,) = failing.store.thread_updates()
    assert (kept.organize, kept.attempts) == (Organize.ARCHIVE, 1)
    assert "timed out" in (kept.last_error or "")


def test_mcp_failure_on_token_mint_does_not_fail_the_tick_or_touch_the_task_files(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = FakeAgentIDE(
        metadata_error=ThreadMetadataUnavailable("thread rename", "T3 token mint failed")
    )

    failing = failing_flush(tmp_path, caplog, stage_passed, ide)

    failure_record(caplog, "rename")
    failure_record(caplog, "settle")
    assert failing.store.thread_updates() == []


def test_a_failed_archive_is_retried_on_the_next_tick_and_dropped_once_it_works(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.ide.archive_error = AgentIDEUnavailable("thread archive", "timed out")
    rig.store.queue_thread_update(entry())
    rig.tick()
    (kept,) = rig.store.thread_updates()
    assert kept.attempts == 1

    rig.ide.archive_error = None
    rig.tick()

    assert rig.store.thread_updates() == []
    assert rig.ide.organized == [(THREAD, Organize.ARCHIVE)] * 2


def test_an_archive_that_keeps_failing_is_dropped_after_ten_attempts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.ide.archive_error = AgentIDEUnavailable("thread archive", "timed out")
    rig.store.queue_thread_update(entry())

    with caplog.at_level(logging.WARNING):
        for _ in range(9):
            rig.tick()
        assert len(rig.store.thread_updates()) == 1
        assert not records_named(caplog, "thread archive abandoned")
        rig.tick()

    assert rig.store.thread_updates() == []
    (abandoned,) = records_named(caplog, "thread archive abandoned")
    assert getattr(abandoned, "task_id", "") == TASK_ID
    assert getattr(abandoned, "attempt", 0) == 10
    assert len(rig.ide.organized) == 10


def test_archiving_a_thread_that_is_already_gone_drops_the_entry(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.ide.archive_error = ThreadNotFound("thread archive", THREAD)
    rig.store.queue_thread_update(entry())

    rig.tick()

    assert rig.store.thread_updates() == []
    assert len(rig.ide.organized) == 1


def session_started(rig: Rig) -> None:
    rig.configure(
        t3=T3Config(provider="claudeAgent", model="claude-opus-5-5"),
        verifier=VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5"),
    )
    artifacts = {k: v for k, v in REVIEW_ARTIFACTS.items() if k != "verdict"}
    rig.seed("ai_review", artifacts={**artifacts, "plan": PLAN})
    rig.tick()
    run = rig.task().run
    assert run is not None
    assert run.session is not None
    assert run.session.thread_id == SESSION_THREAD


def session_finished(rig: Rig) -> TickReport:
    session_started(rig)
    rig.write_report(VERDICT)
    rig.ide.finish(SESSION_THREAD)
    stop_dispatching(rig)
    return rig.tick()


def session_failed(rig: Rig) -> TickReport:
    session_started(rig)
    rig.ide.finish(SESSION_THREAD, ThreadStatus.FAILED)
    stop_dispatching(rig)
    return rig.tick()


def session_entry(attempts: int = 0) -> ThreadOutboxEntry:
    return ThreadOutboxEntry(
        task_id=TASK_ID,
        thread_id=SESSION_THREAD,
        title=SESSION_TITLE,
        organize=Organize.ARCHIVE,
        attempts=attempts,
        is_session=True,
    )


def healthy_after_flush(tmp_path: Path, scenario: Scenario) -> Rig:
    healthy = rig_for(tmp_path / "healthy")
    assert scenario(healthy).errors == []
    failing = rig_for(tmp_path / "failing")
    failing.ide = FakeAgentIDE(metadata_error=AgentIDEUnavailable("thread rename", "timed out"))
    assert scenario(failing).errors == []
    assert task_files(failing) == task_files(healthy)
    return healthy


def session_queue_records(caplog: pytest.LogCaptureFixture) -> None:
    queued = records_named(caplog, "session thread archive queued")
    assert queued
    for record in queued:
        assert record.levelno == logging.INFO
        assert getattr(record, "task_id", "") == TASK_ID
        assert getattr(record, "thread_id", "") == SESSION_THREAD


def test_a_finished_session_run_queues_an_archive_of_its_session_thread(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        rig = healthy_after_flush(tmp_path, session_finished)

    assert (rig.task().status, rig.task().stage) == (Status.QUEUED, "acceptance_run")
    assert (SESSION_THREAD, SESSION_TITLE) in rig.ide.renamed
    started_titles = [started.spec.title for started in rig.ide.started]
    assert SESSION_TITLE in started_titles
    assert (SESSION_THREAD, Organize.ARCHIVE) in rig.ide.organized
    assert (THREAD, Organize.ARCHIVE) not in rig.ide.organized
    assert rig.store.thread_updates() == []
    session_queue_records(caplog)


def test_a_failed_session_run_queues_an_archive_of_its_session_thread(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        rig = healthy_after_flush(tmp_path, session_failed)

    assert (rig.task().status, rig.task().stage) == (Status.QUEUED, "ai_review")
    assert (THREAD, f"0001 ai_review ✗ · {TITLE}") in rig.ide.renamed
    assert (THREAD, Organize.ARCHIVE) not in rig.ide.organized
    assert (SESSION_THREAD, SESSION_TITLE) in rig.ide.renamed
    assert (SESSION_THREAD, Organize.ARCHIVE) in rig.ide.organized
    assert rig.store.thread_updates() == []
    session_queue_records(caplog)


def test_an_operator_cancel_of_a_running_session_stage_archives_the_session_and_the_task_thread(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    session_started(rig)

    Operations(rig.store, rig.clock, rig.ide).cancel(TASK_ID)

    assert rig.ide.organized == []
    assert rig.store.thread_updates() == [
        entry().model_copy(update={"title": f"0001 cancelled · {TITLE}"}),
        session_entry(),
    ]

    before = task_files(rig)
    rig.tick()

    assert rig.ide.organized == [(THREAD, Organize.ARCHIVE), (SESSION_THREAD, Organize.ARCHIVE)]
    assert rig.store.thread_updates() == []
    assert task_files(rig) == before


def test_a_session_archive_does_not_replace_the_main_thread_update(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.store.queue_thread_update(session_entry())
    rig.store.queue_thread_update(entry(Organize.SETTLE))

    assert rig.store.thread_updates() == [entry(Organize.SETTLE), session_entry()]

    before = task_files(rig)
    rig.tick()

    assert rig.ide.organized == [(THREAD, Organize.SETTLE), (SESSION_THREAD, Organize.ARCHIVE)]
    assert (THREAD, f"0001 done · {TITLE}") in rig.ide.renamed
    assert (SESSION_THREAD, SESSION_TITLE) in rig.ide.renamed
    assert rig.store.thread_updates() == []
    assert task_files(rig) == before


def test_a_failed_session_archive_is_retried_and_abandoned_after_ten_attempts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.ide.archive_error = AgentIDEUnavailable("thread archive", "timed out")
    rig.store.queue_thread_update(session_entry())
    before = task_files(rig)

    with caplog.at_level(logging.WARNING):
        for attempt in range(1, 10):
            rig.tick()
            (kept,) = rig.store.thread_updates()
            assert (kept.is_session, kept.attempts) == (True, attempt)
            assert "timed out" in (kept.last_error or "")
            assert not records_named(caplog, "thread archive abandoned")
        rig.tick()

    assert rig.store.thread_updates() == []
    (abandoned,) = records_named(caplog, "thread archive abandoned")
    assert getattr(abandoned, "thread_id", "") == SESSION_THREAD
    assert getattr(abandoned, "attempt", 0) == 10
    assert rig.ide.organized == [(SESSION_THREAD, Organize.ARCHIVE)] * 10
    assert task_files(rig) == before


def test_a_stage_without_a_session_queues_no_session_archive(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        rig = healthy_after_flush(tmp_path, gate_reached)

    assert rig.ide.renamed
    assert {thread_id for thread_id, _ in rig.ide.renamed} == {THREAD}
    assert {thread_id for thread_id, _ in rig.ide.organized} == {THREAD}
    assert not records_named(caplog, "session thread archive queued")


def test_a_failure_to_queue_the_session_archive_does_not_undo_the_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    session_started(rig)

    def broken(_entry: ThreadOutboxEntry) -> None:
        error = OSError("disk full")
        raise error

    monkeypatch.setattr(rig.store, "queue_thread_update", broken)
    rig.write_report(VERDICT)
    rig.ide.finish(SESSION_THREAD)
    stop_dispatching(rig)

    with caplog.at_level(logging.WARNING):
        report = rig.tick()

    assert report.errors == []
    assert (rig.task().status, rig.task().stage) == (Status.QUEUED, "acceptance_run")
    failures = records_named(caplog, "thread update not queued")
    assert SESSION_THREAD in {getattr(record, "thread_id", "") for record in failures}
