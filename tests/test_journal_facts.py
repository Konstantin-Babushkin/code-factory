import logging
from pathlib import Path

import pytest
from factories import run_cli
from tick_harness import PLAN, SPEC, TASK_ID, Rig, rig_for

from code_factory.models import FailureKind, JournalEntry
from code_factory.status import Status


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
