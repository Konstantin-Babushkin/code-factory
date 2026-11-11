import logging
from pathlib import Path

import fakes
import pytest
from factories import run_cli
from tick_harness import PLAN, REVIEW_ARTIFACTS, SPEC, TASK_ID, VERDICT, Rig, rig_for

from code_factory.models import (
    DiffStat,
    FailureKind,
    JournalEntry,
    ModelPrice,
    T3Config,
    TokenUsage,
    VerifierConfig,
)
from code_factory.ports import SourceControlError
from code_factory.status import Status

BASE_SHA = "base-sha-1"
PRICES = {
    "m1": ModelPrice(input=1.0, output=0.0, cache_write=0.0, cache_read=0.0),
    "m2": ModelPrice(input=1.0, output=0.0, cache_write=0.0, cache_read=0.0),
}


def dispatched_command(tmp_path: Path) -> Rig:
    rig = rig_for(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN})
    rig.tick()
    return rig


def finish_command(rig: Rig, exit_code: int) -> None:
    run = rig.task().run
    assert run is not None
    rig.store.write_run_file(TASK_ID, run.run_dir, "verify.log", "output\n")
    rig.store.write_run_file(TASK_ID, run.run_dir, "exit_code", f"{exit_code}\n")


def journal(rig: Rig) -> list[JournalEntry]:
    return rig.store.read_journal(TASK_ID)


def logged_failures(caplog: pytest.LogCaptureFixture, reason: str) -> list[str | None]:
    return [
        r.__dict__["failure"]
        for r in caplog.records
        if r.message == "task transition" and r.__dict__["reason"] == reason
    ]


def test_tracer_a_failing_check_an_operator_reject_and_a_stall_journal_their_kinds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    checks = dispatched_command(tmp_path / "checks")
    finish_command(checks, 1)
    with caplog.at_level(logging.INFO):
        checks.tick()
    failed = journal(checks)[-1]
    assert (failed.reason, failed.failure) == ("stage done fail", FailureKind.CHECKS_FAILED)
    assert logged_failures(caplog, "stage done fail") == ["checks_failed"]

    checks.clock.advance(minutes=30)
    checks.tick()
    assert journal(checks)[-1].reason == "dispatch"
    assert journal(checks)[-1].failure is None

    gate = rig_for(tmp_path / "gate")
    gate.seed("human_review", status=Status.WAITING)
    code, _, _ = run_cli(
        capsys, "--tasks-dir", str(gate.store.tasks_dir), "reject", TASK_ID, "--notes", "x"
    )
    assert code == 0
    assert journal(gate)[-1].failure is FailureKind.HUMAN_REJECTED

    stalled = rig_for(tmp_path / "stall")
    stalled.seed("discuss", has_thread=False)
    stalled.tick()
    stalled.clock.advance(minutes=16)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        stalled.tick()
    assert journal(stalled)[-1].failure is FailureKind.STALLED
    assert logged_failures(caplog, "run stalled") == ["stalled"]


def test_a_transition_that_is_not_a_failure_records_no_kind(tmp_path: Path) -> None:
    rig = dispatched_command(tmp_path)
    finish_command(rig, 0)

    rig.tick()

    (finished,) = [e for e in journal(rig) if e.reason == "stage done ok"]
    assert finished.failure is None


def published_rig(tmp_path: Path, *, base_sha: str | None = BASE_SHA) -> Rig:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS, changes={"base_sha": base_sha})
    rig.tick()
    return rig


def test_the_publish_line_carries_the_diff_of_the_worktree_against_the_base(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS, changes={"base_sha": BASE_SHA})
    worktree = rig.task().worktree
    assert worktree is not None
    rig.source_control.diff_stats[worktree] = DiffStat(files=2, added=10, removed=3)
    rig.tick()

    rig.tick()

    published = journal(rig)[-1]
    assert published.to_status is Status.WAITING
    assert published.diff == DiffStat(files=2, added=10, removed=3)
    assert rig.source_control.diffed == [(worktree, BASE_SHA)]
    assert all(entry.diff is None for entry in journal(rig)[:-1])


def test_a_diff_that_cannot_be_read_is_logged_and_the_transition_still_commits(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = published_rig(tmp_path)
    rig.source_control.diff_stat_error = SourceControlError("git diff", "boom")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    published = journal(rig)[-1]
    assert (published.to_status, published.diff) == (Status.WAITING, None)
    (warning,) = [r for r in caplog.records if r.message == "diff not recorded"]
    assert warning.__dict__["task_id"] == TASK_ID
    assert "boom" in warning.__dict__["reason"]


def test_a_task_without_a_base_sha_publishes_with_no_diff_and_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = published_rig(tmp_path, base_sha=None)

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert journal(rig)[-1].diff is None
    (warning,) = [r for r in caplog.records if r.message == "diff not recorded"]
    assert warning.__dict__["reason"] == "base sha or worktree unknown"
    assert rig.source_control.diffed == []


def usage_of(model: str, message_id: str, count: int = 1000) -> TokenUsage:
    return TokenUsage(
        message_id=message_id,
        model=model,
        at=fakes.FAKE_NOW,
        input_tokens=count,
        output_tokens=0,
        cache_write_tokens=0,
        cache_read_tokens=0,
    )


def test_a_run_end_line_lists_the_sorted_distinct_models_of_the_run(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.configure(prices=PRICES)
    rig.seed("discuss", has_thread=False)
    rig.tick()
    worktree = rig.task().worktree
    assert worktree is not None
    rig.usage.by_cwd[worktree] = [usage_of("m2", "1"), usage_of("m1", "2"), usage_of("m2", "3")]
    rig.write_report(SPEC)
    rig.settle_thread()

    with caplog.at_level(logging.INFO):
        rig.tick()

    finished = journal(rig)[-1]
    assert finished.reason == "stage done ok"
    assert finished.models == ["m1", "m2"]
    (record,) = [
        r
        for r in caplog.records
        if r.message == "task transition" and r.__dict__["reason"] == "stage done ok"
    ]
    assert record.__dict__["models"] == ["m1", "m2"]
    assert journal(rig)[-2].models == []


def test_a_provider_with_no_usage_reader_records_its_configured_model(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(
        t3=T3Config(provider=fakes.CLAUDE_PROVIDER, model="m1"),
        verifier=VerifierConfig(provider="codex", model="gpt-5"),
    )
    artifacts = {name: body for name, body in REVIEW_ARTIFACTS.items() if name != "verdict"}
    rig.seed("ai_review", artifacts={**artifacts, "plan": PLAN})
    rig.tick()
    rig.write_report(VERDICT)
    rig.ide.finish("thread-2")

    rig.tick()

    finished = [e for e in journal(rig) if e.reason == "stage done ok"][-1]
    assert finished.models == ["gpt-5"]
