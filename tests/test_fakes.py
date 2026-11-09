from collections import deque
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, FakeCodeHost, FakeNotifier, thread_state

from code_factory.models import PrRef, PrState, ThreadStatus
from code_factory.ports import AgentIDEError, CodeHostError, NotifierError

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


def test_a_scripted_code_host_error_is_raised_once_by_the_next_call() -> None:
    host = FakeCodeHost(error=CodeHostError("pr list", "boom"))

    with pytest.raises(CodeHostError):
        host.find_pr("cf/T-0001")

    assert host.find_pr("cf/T-0001") is None


def test_pr_state_walks_the_scripted_states_and_stays_on_the_last() -> None:
    url = "https://code.example/o/r/pull/1"
    host = FakeCodeHost(states={url: deque([PrState.OPEN, PrState.MERGED])})

    assert [host.pr_state(url), host.pr_state(url), host.pr_state(url)] == [
        PrState.OPEN,
        PrState.MERGED,
        PrState.MERGED,
    ]


def test_created_prs_get_distinct_urls() -> None:
    host = FakeCodeHost(prs={"cf/T-0001": PrRef(url="https://code.example/o/r/pull/1")})
    host.states["https://code.example/o/r/pull/1"] = deque([PrState.CLOSED])

    first = host.create_draft_pr(base="main", head="cf/T-0001", title="t", body="b")
    host.states[first.url] = deque([PrState.MERGED])
    second = host.create_draft_pr(base="main", head="cf/T-0001", title="t", body="b")

    assert len({first.url, second.url, "https://code.example/o/r/pull/1"}) == 3


def test_a_scripted_notifier_error_is_raised_once_and_the_message_is_not_recorded() -> None:
    notifier = FakeNotifier(error=NotifierError("boom"))

    with pytest.raises(NotifierError):
        notifier.send("a")
    notifier.send("b")

    assert notifier.sent == ["b"]
