from collections import deque
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, thread_state

from code_factory.models import ThreadStatus
from code_factory.ports import AgentIDEError

CHECKOUT = Path("/factory/repos/spike")


def test_a_scripted_ide_error_is_raised_once_by_the_next_call() -> None:
    ide = FakeAgentIDE(error=AgentIDEError("thread list", "boom"))

    with pytest.raises(AgentIDEError):
        ide.find_thread(CHECKOUT, "cf/T-0001")

    assert ide.find_thread(CHECKOUT, "cf/T-0001") is None


def test_show_walks_the_scripted_states_and_stays_on_the_last() -> None:
    busy = thread_state("t-1", ThreadStatus.BUSY, branch="cf/T-0001", active_run_id="r-1")
    idle = thread_state("t-1", ThreadStatus.IDLE, branch="cf/T-0001")
    ide = FakeAgentIDE(states={"t-1": deque([busy, idle])})

    assert [ide.show("t-1"), ide.show("t-1"), ide.show("t-1")] == [busy, idle, idle]


def test_thread_state_without_a_branch_has_no_worktree() -> None:
    assert thread_state("t-1", ThreadStatus.BUSY, branch=None).worktree_path is None
