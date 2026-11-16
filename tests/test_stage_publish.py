import logging
from collections import deque
from pathlib import Path

import pytest
from factories import make_task
from fakes import (
    FAKE_NOW,
    CreatedPr,
    FakeCodeHost,
    FakeSourceControl,
)

from code_factory.models import (
    FactoryConfig,
    Outcome,
    PrRef,
    PrState,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    TargetConfig,
)
from code_factory.ports import (
    CodeHost,
    CodeHostError,
    PrAlreadyExists,
    PushRejected,
    SourceControlError,
)
from code_factory.reports import StageReport
from code_factory.stages.publish_pr import RESTORE_MESSAGE, REUSABLE_PR_STATES, PublishExecutor
from code_factory.stages.registry import Finished, RunIntent, StageContext, StageSetupError
from code_factory.status import Status

STAGE = StageSpec(name="publish", kind=StageKind.PUBLISH_PR)
WORKTREE = Path("/fake/worktree")
CHECKOUT = Path("/fake/checkout")
BRANCH = "cf/T-0001-sample-task"
BODY = "rendered pr body"
TITLE = "T-0001: Sample task"
EXISTING_URL = "https://code.example/o/r/pull/41"
LOGGER_NAME = "code_factory.stages.publish_pr"


def ctx_of(
    *,
    worktree: Path | None = WORKTREE,
    branch: str | None = BRANCH,
    checkout: Path | None = CHECKOUT,
    base_sha: str | None = None,
    base_owned: tuple[str, ...] = (),
) -> StageContext:
    task = make_task(Status.RUNNING, stage=STAGE.name, task_id="T-0001").model_copy(
        update={"worktree": worktree, "branch": branch, "base_sha": base_sha}
    )
    return StageContext(
        task=task,
        stage=STAGE,
        run=RunLease(id="publish:1", run_dir="01-publish"),
        run_dir=Path("/fake/run"),
        message=BODY,
        config=FactoryConfig(
            target=TargetConfig(
                repo_url="git@github.com:o/r.git",
                checkout=checkout,
                base_owned_paths=list(base_owned),
            )
        ),
        now=FAKE_NOW,
    )


class Hosts:
    def __init__(self, host: CodeHost) -> None:
        self.host = host
        self.checkouts: list[Path] = []

    def __call__(self, checkout: Path) -> CodeHost:
        self.checkouts.append(checkout)
        return self.host


def host_with_pr(state: PrState, url: str = EXISTING_URL) -> FakeCodeHost:
    host = FakeCodeHost()
    host.prs[BRANCH] = PrRef(url=url)
    host.states[url] = deque([state])
    return host


class RacingHost(FakeCodeHost):
    def __init__(self, raced_url: str | None, *, is_found_afterwards: bool) -> None:
        super().__init__()
        self.raced_url = raced_url
        self.is_found_afterwards = is_found_afterwards
        self.find_calls = 0
        self.states[EXISTING_URL] = deque([PrState.OPEN])

    def find_pr(self, head: str) -> PrRef | None:
        del head
        self.find_calls += 1
        if self.find_calls == 1 or not self.is_found_afterwards:
            return None
        return PrRef(url=EXISTING_URL)

    def create_draft_pr(self, *, base: str, head: str, title: str, body: str) -> PrRef:
        del base, title, body
        raise PrAlreadyExists(head, self.raced_url)


class FailingUpdateHost(FakeCodeHost):
    def update_pr_body(self, pr_url: str, body: str) -> None:
        del pr_url, body
        error = CodeHostError("pr edit", "boom")
        raise error


def test_a_new_branch_is_pushed_and_opens_a_draft_pr_with_the_rendered_body() -> None:
    git_fake, host = FakeSourceControl(), FakeCodeHost()
    hosts = Hosts(host)

    started = PublishExecutor(git_fake, hosts).start(ctx_of())

    assert git_fake.committed == []
    assert git_fake.excluded == [WORKTREE]
    assert git_fake.pushed == [(WORKTREE, BRANCH)]
    assert host.created == [CreatedPr("main", BRANCH, TITLE, BODY)]
    assert hosts.checkouts == [CHECKOUT]
    created_url = host.prs[BRANCH].url
    assert started.facts == RunFacts(pr_url=created_url, pr_state=PrState.OPEN)


def test_poll_finishes_ok_without_facts() -> None:
    polled = PublishExecutor(FakeSourceControl(), Hosts(FakeCodeHost())).poll(ctx_of())

    assert polled == Finished(StageReport(outcome=Outcome.OK), RunFacts())


@pytest.mark.parametrize("state", sorted(REUSABLE_PR_STATES))
def test_an_open_or_changes_requested_pr_is_reused_with_its_state(state: PrState) -> None:
    host = host_with_pr(state)

    started = PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert host.created == []
    assert started.facts == RunFacts(pr_url=EXISTING_URL, pr_state=state)


@pytest.mark.parametrize("state", sorted(REUSABLE_PR_STATES))
def test_a_reused_pr_gets_update_pr_body_with_the_rendered_body(
    state: PrState, caplog: pytest.LogCaptureFixture
) -> None:
    host = host_with_pr(state)
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)

    PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert host.updated_bodies == [(EXISTING_URL, BODY)]
    updates = [r for r in caplog.records if r.getMessage() == "pr body updated"]
    assert [vars(record)["pr_url"] for record in updates] == [EXISTING_URL]


@pytest.mark.parametrize("state", [PrState.CLOSED, PrState.MERGED])
def test_a_finished_pr_for_the_branch_is_not_reused(state: PrState) -> None:
    host = host_with_pr(state)

    started = PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert len(host.created) == 1
    assert started.facts.pr_url != EXISTING_URL
    assert started.facts.pr_state is PrState.OPEN


def test_a_pr_created_by_a_racing_run_is_used_by_its_url() -> None:
    host = RacingHost(EXISTING_URL, is_found_afterwards=False)

    started = PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert started.facts == RunFacts(pr_url=EXISTING_URL, pr_state=PrState.OPEN)


def test_a_racing_pr_gets_update_pr_body_too() -> None:
    host = RacingHost(EXISTING_URL, is_found_afterwards=False)

    PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert host.updated_bodies == [(EXISTING_URL, BODY)]


@pytest.mark.parametrize("state", [None, PrState.CLOSED, PrState.MERGED])
def test_a_new_pr_skips_update_pr_body(state: PrState | None) -> None:
    host = FakeCodeHost() if state is None else host_with_pr(state)

    PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert host.updated_bodies == []


def test_a_failed_update_pr_body_fails_the_start() -> None:
    host = FailingUpdateHost()
    host.prs[BRANCH] = PrRef(url=EXISTING_URL)
    host.states[EXISTING_URL] = deque([PrState.OPEN])

    with pytest.raises(CodeHostError):
        PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())


def test_a_racing_pr_without_a_url_is_looked_up_again() -> None:
    host = RacingHost(None, is_found_afterwards=True)

    started = PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())

    assert started.facts == RunFacts(pr_url=EXISTING_URL, pr_state=PrState.OPEN)


def test_a_racing_pr_that_cannot_be_found_is_an_error() -> None:
    host = RacingHost(None, is_found_afterwards=False)

    with pytest.raises(CodeHostError):
        PublishExecutor(FakeSourceControl(), Hosts(host)).start(ctx_of())


def test_a_rejected_push_stops_before_any_code_host_call() -> None:
    git_fake = FakeSourceControl(error=PushRejected(BRANCH, "stale info"))
    hosts = Hosts(FakeCodeHost())

    with pytest.raises(PushRejected):
        PublishExecutor(git_fake, hosts).start(ctx_of())

    assert hosts.checkouts == []


def test_starting_twice_pushes_twice_and_opens_one_pr() -> None:
    git_fake, host = FakeSourceControl(), FakeCodeHost()
    executor = PublishExecutor(git_fake, Hosts(host))

    first = executor.start(ctx_of())
    second = executor.start(ctx_of())

    assert len(git_fake.pushed) == 2
    assert len(host.created) == 1
    assert first.facts == second.facts


def test_only_the_task_branch_is_pushed() -> None:
    git_fake = FakeSourceControl()

    PublishExecutor(git_fake, Hosts(FakeCodeHost())).start(ctx_of())

    assert [branch for _, branch in git_fake.pushed] == [BRANCH]
    assert git_fake.cleaned == []


def test_each_decision_is_logged_with_the_branch(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)

    PublishExecutor(FakeSourceControl(), Hosts(FakeCodeHost())).start(ctx_of())

    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["branch pushed for review", "pr created"]
    assert {vars(record)["branch"] for record in caplog.records} == {BRANCH}


@pytest.mark.parametrize(
    "ctx",
    [ctx_of(worktree=None), ctx_of(branch=None), ctx_of(checkout=None)],
    ids=["no worktree", "no branch", "no checkout"],
)
def test_a_task_that_cannot_be_published_is_a_setup_error(ctx: StageContext) -> None:
    executor = PublishExecutor(FakeSourceControl(), Hosts(FakeCodeHost()))

    with pytest.raises(StageSetupError):
        executor.prepare(ctx)
    with pytest.raises(StageSetupError):
        executor.start(ctx)


def test_prepare_has_no_baseline_and_the_stage_uses_no_agent_workdir() -> None:
    executor = PublishExecutor(FakeSourceControl(), Hosts(FakeCodeHost()))

    assert executor.prepare(ctx_of()) == RunIntent()
    assert executor.workdir(ctx_of()) is None
    executor.cancel(ctx_of())


@pytest.mark.parametrize("hostile", ["main", "cf/T-0002-sample-task", "cf/T-0001-sample-task-x"])
def test_a_branch_the_runner_did_not_choose_is_never_pushed(hostile: str) -> None:
    git_fake = FakeSourceControl()
    executor = PublishExecutor(git_fake, Hosts(FakeCodeHost()))
    ctx = ctx_of(branch=hostile)

    with pytest.raises(SourceControlError, match=hostile):
        executor.prepare(ctx)
    with pytest.raises(SourceControlError, match=hostile):
        executor.start(ctx)

    assert git_fake.pushed == []
    assert git_fake.committed == []


STATE_PATH = ".planning/STATE.md"


class OrderedSourceControl(FakeSourceControl):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def exclude_scratch(self, worktree: Path) -> bool:
        self.calls.append("exclude")
        return super().exclude_scratch(worktree)

    def leftover_paths(self, worktree: Path) -> tuple[str, ...]:
        self.calls.append("leftovers")
        return super().leftover_paths(worktree)

    def restore_paths(self, worktree: Path, ref: str, paths: list[str], message: str) -> bool:
        self.calls.append("restore")
        return super().restore_paths(worktree, ref, paths, message)

    def push(self, worktree: Path, branch: str) -> None:
        self.calls.append("push")
        super().push(worktree, branch)


def test_base_owned_paths_are_restored_to_the_rebased_base_before_the_push() -> None:
    git_fake = OrderedSourceControl()

    PublishExecutor(git_fake, Hosts(FakeCodeHost())).start(
        ctx_of(base_sha="base-sha-9", base_owned=(STATE_PATH,))
    )

    assert git_fake.calls == ["exclude", "leftovers", "restore", "push"]
    assert git_fake.restored == [(WORKTREE, "base-sha-9", (STATE_PATH,), RESTORE_MESSAGE)]


LEFTOVERS_WARNING = "unverified leftovers left out of publish"


def test_publish_leaves_leftovers_uncommitted(caplog: pytest.LogCaptureFixture) -> None:
    git_fake, host = FakeSourceControl(leftovers=(".env", "notes.txt")), FakeCodeHost()

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        PublishExecutor(git_fake, Hosts(host)).start(ctx_of())

    assert git_fake.committed == []
    assert git_fake.pushed == [(WORKTREE, BRANCH)]
    assert host.created == [CreatedPr("main", BRANCH, TITLE, BODY)]
    warnings = [r for r in caplog.records if r.getMessage() == LEFTOVERS_WARNING]
    assert [r.__dict__["count"] for r in warnings] == [2]
    assert not any(".env" in r.getMessage() for r in caplog.records)


def test_publish_excludes_scratch_before_reading_leftovers() -> None:
    git_fake = OrderedSourceControl()

    PublishExecutor(git_fake, Hosts(FakeCodeHost())).start(ctx_of())

    assert git_fake.calls == ["exclude", "leftovers", "push"]


def test_publish_without_leftovers_logs_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        PublishExecutor(FakeSourceControl(), Hosts(FakeCodeHost())).start(ctx_of())

    assert LEFTOVERS_WARNING not in [r.getMessage() for r in caplog.records]


def test_no_base_owned_paths_restores_nothing() -> None:
    git_fake = FakeSourceControl()

    PublishExecutor(git_fake, Hosts(FakeCodeHost())).start(ctx_of(base_sha="base-sha-9"))

    assert git_fake.restored == []
    assert git_fake.pushed == [(WORKTREE, BRANCH)]


@pytest.mark.parametrize("is_restored", [True, False])
def test_the_restore_decision_is_logged(
    caplog: pytest.LogCaptureFixture, *, is_restored: bool
) -> None:
    git_fake = FakeSourceControl(restore_changes=is_restored)

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        PublishExecutor(git_fake, Hosts(FakeCodeHost())).start(
            ctx_of(base_sha="base-sha-9", base_owned=(STATE_PATH,))
        )

    expected = "base-owned paths restored" if is_restored else "base-owned paths untouched"
    assert expected in [record.getMessage() for record in caplog.records]


@pytest.mark.parametrize("step", ["prepare", "start"])
def test_base_owned_paths_without_a_base_sha_refuse_and_push_nothing(step: str) -> None:
    git_fake = FakeSourceControl()
    executor = PublishExecutor(git_fake, Hosts(FakeCodeHost()))
    ctx = ctx_of(base_owned=(STATE_PATH,))

    with pytest.raises(StageSetupError, match="base sha"):
        executor.prepare(ctx) if step == "prepare" else executor.start(ctx)

    assert git_fake.restored == []
    assert git_fake.pushed == []
