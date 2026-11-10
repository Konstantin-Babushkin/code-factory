from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fakes import FakeAgentIDE
from tick_harness import BRANCH, SPEC, THREAD, Rig, rig_for

from code_factory.models import SendReceipt, ThreadSpec, ThreadStart, ThreadState
from code_factory.ports import AgentIDEError
from code_factory.status import Status

SECOND_TASK = "T-0002"
DETAIL = "unexpected output shape"
MAX_ATTEMPTS = 3
BACKED_OFF_LONG_ENOUGH_MINUTES = 31
NEVER_STALLED_MINUTES = 100_000


@dataclass
class FailingIDE(FakeAgentIDE):
    show_fails: set[str] = field(default_factory=set)
    send_fails: set[str] = field(default_factory=set)
    start_fails: set[str] = field(default_factory=set)

    def show(self, thread_id: str) -> ThreadState:
        if thread_id in self.show_fails:
            error = AgentIDEError("thread show", DETAIL)
            raise error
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
