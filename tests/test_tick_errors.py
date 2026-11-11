import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, FakeCodeHost
from tick_harness import BRANCH, SPEC, TASK_ID, THREAD, Rig, rig_for

from code_factory.models import PrState, SendReceipt, ThreadSpec, ThreadStart, ThreadState
from code_factory.ports import AgentIDEError
from code_factory.status import Status

SECOND_TASK = "T-0002"
DETAIL = "unexpected output shape"
PR_URL = "https://code.example/o/r/pull/1"
SECOND_PR_URL = "https://code.example/o/r/pull/2"
MAX_ATTEMPTS = 3
BACKED_OFF_LONG_ENOUGH_MINUTES = 31
NEVER_STALLED_MINUTES = 100_000


@dataclass
class FailingIDE(FakeAgentIDE):
    show_fails: set[str] = field(default_factory=set)
    send_fails: set[str] = field(default_factory=set)
    start_fails: set[str] = field(default_factory=set)
    crash_on_show: set[str] = field(default_factory=set)
    crash: Exception = field(default_factory=lambda: RuntimeError("boom"))

    def show(self, thread_id: str) -> ThreadState:
        if thread_id in self.show_fails:
            error = AgentIDEError("thread show", DETAIL)
            raise error
        if thread_id in self.crash_on_show:
            raise self.crash
        return super().show(thread_id)

    def send(self, thread_id: str, message: str) -> SendReceipt:
        if thread_id in self.send_fails:
            error = AgentIDEError("thread send", DETAIL)
            raise error
        return super().send(thread_id, message)

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        if spec.branch in self.start_fails:
            error = AgentIDEError("thread start", DETAIL)
            raise error
        return super().start_thread(checkout, message, spec)


@dataclass
class CrashingCodeHost(FakeCodeHost):
    crash_urls: set[str] = field(default_factory=set)

    def pr_state(self, pr_url: str) -> PrState:
        if pr_url in self.crash_urls:
            error = RuntimeError("boom")
            raise error
        return super().pr_state(pr_url)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    stage: str
    has_thread: bool
    poison: Callable[[FailingIDE], None]
    clean_ticks_first: int = 0


SCENARIOS = [
    Scenario(
        "show while preparing a dispatch",
        "plan",
        True,
        lambda ide: ide.show_fails.add(THREAD),
    ),
    Scenario(
        "show while polling a run",
        "plan",
        True,
        lambda ide: ide.show_fails.add(THREAD),
        clean_ticks_first=1,
    ),
    Scenario(
        "send of the stage message",
        "plan",
        True,
        lambda ide: ide.send_fails.add(THREAD),
    ),
    Scenario(
        "start_thread of the first stage",
        "discuss",
        False,
        lambda ide: ide.start_fails.add(BRANCH),
    ),
]


def prepare_two_tasks(rig: Rig, scenario: Scenario) -> None:
    rig.configure(stall_timeout_minutes=NEVER_STALLED_MINUTES)
    rig.seed(
        scenario.stage,
        has_thread=scenario.has_thread,
        artifacts={"spec": SPEC} if scenario.stage == "plan" else None,
    )
    rig.seed("discuss", task_id=SECOND_TASK, has_thread=False)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda scenario: scenario.scenario_id)
def test_a_bare_ide_error_ends_in_failed_and_starves_no_other_task(
    tmp_path: Path, scenario: Scenario
) -> None:
    rig = rig_for(tmp_path)
    ide = FailingIDE()
    rig.ide = ide
    prepare_two_tasks(rig, scenario)
    for _ in range(scenario.clean_ticks_first):
        rig.tick()
        rig.clock.advance(minutes=BACKED_OFF_LONG_ENOUGH_MINUTES)
    scenario.poison(ide)

    for _ in range(MAX_ATTEMPTS + 2):
        rig.tick()
        rig.clock.advance(minutes=BACKED_OFF_LONG_ENOUGH_MINUTES)

    broken, healthy = rig.task(), rig.task(SECOND_TASK)
    assert broken.status is Status.FAILED
    assert broken.last_error is not None
    assert DETAIL in broken.last_error
    assert broken.stage_attempts == {scenario.stage: MAX_ATTEMPTS}
    assert broken.not_before is None
    assert (healthy.status, healthy.stage_attempts, healthy.last_error) == (
        Status.RUNNING,
        {},
        None,
    )
    assert healthy.run is not None
    assert healthy.run.sent_at is not None


def records_named(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def bytes_of(rig: Rig, task_id: str) -> dict[str, bytes]:
    return {name: body for name, body in rig.snapshot().items() if name.startswith(f"{task_id}-")}


def test_a_crash_while_polling_one_task_is_isolated_and_the_other_task_is_dispatched(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    ide = FailingIDE()
    rig.ide = ide
    rig.seed("plan", artifacts={"spec": SPEC})
    rig.tick()
    rig.seed("discuss", task_id=SECOND_TASK, has_thread=False)
    ide.crash_on_show.add(THREAD)
    before = bytes_of(rig, TASK_ID)

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    assert report.decisions
    assert rig.task(SECOND_TASK).status is Status.RUNNING
    assert bytes_of(rig, TASK_ID) == before
    (record,) = records_named(caplog, "task step failed")
    assert record.levelno == logging.ERROR
    assert record.__dict__["task_id"] == TASK_ID
    assert str(record.__dict__["reason"]).startswith("reconcile: RuntimeError")
    assert record.exc_info is not None


def test_a_crash_while_dispatching_one_task_is_isolated_and_the_other_task_is_dispatched(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    ide = FailingIDE()
    rig.ide = ide
    rig.seed("plan", artifacts={"spec": SPEC})
    rig.seed("discuss", task_id=SECOND_TASK, has_thread=False)
    ide.crash_on_show.add(THREAD)
    before = bytes_of(rig, TASK_ID)

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert rig.task(SECOND_TASK).status is Status.RUNNING
    assert bytes_of(rig, TASK_ID) == before
    assert not rig.exists("runs/01-plan")
    (record,) = records_named(caplog, "task step failed")
    assert record.__dict__["task_id"] == TASK_ID
    assert str(record.__dict__["reason"]).startswith("dispatch: RuntimeError")
    assert record.exc_info is not None


def test_a_crash_in_one_pr_gate_check_is_isolated_and_the_other_gate_is_checked(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    host = CrashingCodeHost(crash_urls={PR_URL})
    rig.code_host = host
    for task_id, url in ((TASK_ID, PR_URL), (SECOND_TASK, SECOND_PR_URL)):
        rig.seed(
            "human_review",
            status=Status.WAITING,
            task_id=task_id,
            changes={"pr_url": url, "pr_state": PrState.OPEN},
        )
    host.states[SECOND_PR_URL] = deque([PrState.MERGED])
    before = bytes_of(rig, TASK_ID)

    with caplog.at_level(logging.INFO):
        rig.tick()

    assert rig.task(SECOND_TASK).status is Status.DONE
    assert bytes_of(rig, TASK_ID) == before
    (record,) = records_named(caplog, "task step failed")
    assert record.__dict__["task_id"] == TASK_ID
    assert str(record.__dict__["reason"]).startswith("pr gate: RuntimeError")


def test_an_assertion_error_in_a_task_step_propagates(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    ide = FailingIDE(crash=AssertionError("invariant broken"))
    rig.ide = ide
    rig.seed("plan", artifacts={"spec": SPEC})
    rig.tick()
    ide.crash_on_show.add(THREAD)

    with pytest.raises(AssertionError, match="invariant broken"):
        rig.tick()
