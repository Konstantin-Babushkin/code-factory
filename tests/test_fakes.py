from collections import deque
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, FakeCodeHost, FakeNotifier, FakeSourceControl, thread_state

from code_factory.models import Clean, Conflict, PrRef, PrState, ThreadStatus
from code_factory.ports import AgentIDEError, CodeHostError, NotifierError, PushRejected

CHECKOUT = Path("/factory/repos/spike")


def test_a_scripted_ide_error_is_raised_once_by_the_next_call() -> None:
    ide = FakeAgentIDE(error=AgentIDEError("thread list", "boom"))

    with pytest.raises(AgentIDEError):
        ide.find_thread(CHECKOUT, "cf/T-0001", "T-0001")

    assert ide.find_thread(CHECKOUT, "cf/T-0001", "T-0001") is None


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


WORKTREE = Path("/fake/worktrees/cf-T-0001")


def test_source_control_rebase_follows_the_script_and_tracks_the_open_rebase() -> None:
    conflict = Conflict(("a.py",))
    git = FakeSourceControl(rebase_outcomes=deque([conflict]), continue_outcomes=deque([Clean()]))

    assert git.rebase(WORKTREE, "main") == conflict
    assert git.rebase_in_progress(WORKTREE) is True
    assert git.continue_rebase(WORKTREE) == Clean()
    assert git.rebase_in_progress(WORKTREE) is False
    assert git.rebased == [(WORKTREE, "main")]
    assert git.continued == [WORKTREE]


def test_source_control_abort_ends_the_open_rebase() -> None:
    git = FakeSourceControl(in_progress=True)

    git.abort_rebase(WORKTREE)

    assert git.in_progress is False
    assert git.aborted == [WORKTREE]


def test_source_control_records_commit_push_and_clean_up() -> None:
    git = FakeSourceControl()

    git.commit_leftovers(WORKTREE, "wip")
    git.exclude_scratch(WORKTREE)
    git.push(WORKTREE, "cf/T-0001")
    git.clean_up(CHECKOUT, WORKTREE, "cf/T-0001")

    assert git.committed == [(WORKTREE, "wip")]
    assert git.excluded == [WORKTREE]
    assert FakeSourceControl(leftovers=("x",)).leftover_paths(WORKTREE) == ("x",)
    assert git.pushed == [(WORKTREE, "cf/T-0001")]
    assert git.cleaned == [(CHECKOUT, WORKTREE, "cf/T-0001")]


def test_a_scripted_source_control_error_is_raised_once() -> None:
    git = FakeSourceControl(error=PushRejected("cf/T-0001", "non-fast-forward"))

    with pytest.raises(PushRejected, match="push failed: non-fast-forward"):
        git.push(WORKTREE, "cf/T-0001")

    git.push(WORKTREE, "cf/T-0001")
    assert git.pushed == [(WORKTREE, "cf/T-0001")]
