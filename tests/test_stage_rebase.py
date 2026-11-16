import logging
from collections import deque
from pathlib import Path

import pytest
from factories import make_task
from fakes import FAKE_NOW, FakeAgentIDE, FakeSourceControl
from gitrepos import BRANCH, Repos, commit_file, git, make_conflict, make_repos, publish_base

from code_factory.clients.git import PROGRAM, GitClient
from code_factory.models import (
    Clean,
    Conflict,
    FactoryConfig,
    Outcome,
    RunLease,
    StageKind,
    StageSpec,
    TargetConfig,
    ThreadSpec,
    ThreadStatus,
)
from code_factory.ports import SourceControl
from code_factory.reports import RebaseResult
from code_factory.stages.rebase import RebaseExecutor, conflict_message
from code_factory.stages.registry import (
    Finished,
    RunError,
    RunIntent,
    Running,
    StageContext,
    StageSetupError,
)
from code_factory.stages.worktree import LEFTOVERS_MESSAGE
from code_factory.status import Status

STAGE = StageSpec(name="sync", kind=StageKind.REBASE)
WORKTREE = Path("/fake/worktree")
TASK_BRANCH = "cf/T-0001-sample-task"
SPEC = ThreadSpec(
    title="0001 sync · Sample task",
    worktree_base="main",
    branch=TASK_BRANCH,
    task_id="T-0001",
    agent=None,
)
FETCHED = "base-sha-1"
LOGGER_NAME = "code_factory.stages.rebase"
RUN_LOGGER_NAME = "code_factory.stages.agent_run"


def config_of(max_attempts: int = 3) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"), max_attempts_per_stage=max_attempts
    )


def lease_of(**fields: object) -> RunLease:
    return RunLease(id="sync:1", run_dir="01-sync", baseline_run_id="run-1", **fields)  # type: ignore[arg-type]


def ctx_of(
    run_dir: Path,
    *,
    run: RunLease | None = None,
    worktree: Path | None = WORKTREE,
    thread_id: str | None = "thread-1",
    base_sha: str | None = FETCHED,
    max_attempts: int = 3,
) -> StageContext:
    task = make_task(Status.RUNNING, stage=STAGE.name, task_id="T-0001").model_copy(
        update={"worktree": worktree, "thread_id": thread_id, "base_sha": base_sha}
    )
    return StageContext(
        task=task,
        stage=STAGE,
        run=run or lease_of(),
        run_dir=run_dir,
        message="",
        config=config_of(max_attempts),
        now=FAKE_NOW,
    )


def idle_ide() -> FakeAgentIDE:
    ide = FakeAgentIDE()
    ide.start_thread(Path("/repo"), "go", SPEC)
    ide.finish("thread-1")
    return ide


def conflicting(*files: str) -> FakeSourceControl:
    return FakeSourceControl(rebase_outcomes=deque([Conflict(files)]))


def test_prepare_reads_the_baseline_of_the_task_thread(tmp_path: Path) -> None:
    executor = RebaseExecutor(idle_ide(), FakeSourceControl())

    assert executor.prepare(ctx_of(tmp_path)) == RunIntent("run-1")


def test_a_clean_rebase_finishes_on_the_next_poll_without_any_agent_turn(tmp_path: Path) -> None:
    ide, git_fake = idle_ide(), FakeSourceControl()
    executor = RebaseExecutor(ide, git_fake)

    started = executor.start(ctx_of(tmp_path, base_sha=None))
    polled = executor.poll(ctx_of(tmp_path, run=started.run, base_sha=started.facts.base_sha))

    assert git_fake.committed == [(WORKTREE, LEFTOVERS_MESSAGE)]
    assert git_fake.fetched == [(WORKTREE, "main")]
    assert git_fake.rebased == [(WORKTREE, FETCHED)]
    assert started.run.agent_run_id is None
    assert started.facts.base_sha == FETCHED
    assert polled == Finished(RebaseResult(outcome=Outcome.OK, base_sha=FETCHED), started.facts)
    assert ide.sent == []


class OrderedSourceControl(FakeSourceControl):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def exclude_scratch(self, worktree: Path) -> bool:
        self.calls.append("exclude")
        return super().exclude_scratch(worktree)

    def commit_leftovers(self, worktree: Path, message: str) -> bool:
        self.calls.append("leftovers")
        return super().commit_leftovers(worktree, message)

    def fetch_base(self, worktree: Path, base_ref: str) -> str:
        self.calls.append("fetch")
        return super().fetch_base(worktree, base_ref)


def test_rebase_excludes_scratch_before_committing_leftovers(tmp_path: Path) -> None:
    git_fake = OrderedSourceControl()

    RebaseExecutor(idle_ide(), git_fake).start(ctx_of(tmp_path, base_sha=None))

    assert git_fake.calls == ["exclude", "leftovers", "fetch"]


def test_a_conflict_sends_one_message_naming_the_base_and_the_files(tmp_path: Path) -> None:
    ide = idle_ide()
    executor = RebaseExecutor(ide, conflicting("a.py", "b.py"))

    started = executor.start(ctx_of(tmp_path))

    assert len(ide.sent) == 1
    assert ide.sent[0].thread_id == "thread-1"
    assert ide.sent[0].message == conflict_message("main", ("a.py", "b.py"))
    assert "a.py" in ide.sent[0].message
    assert "b.py" in ide.sent[0].message
    assert started.run.agent_run_id == "run-2"
    assert started.run.heartbeat_at == FAKE_NOW


def test_the_conflict_message_tells_the_agent_to_stage_and_not_to_drive_the_rebase() -> None:
    message = conflict_message("main", ("a.py",))

    assert "git add" in message
    assert "Do not commit" in message
    assert "continue or abort" in message


def test_poll_while_the_conflict_turn_is_busy_keeps_running_with_a_heartbeat(
    tmp_path: Path,
) -> None:
    ide = idle_ide()
    executor = RebaseExecutor(ide, conflicting("a.py"))
    started = executor.start(ctx_of(tmp_path))

    polled = executor.poll(ctx_of(tmp_path, run=started.run))

    assert isinstance(polled, Running)
    assert polled.run.agent_run_id == "run-2"
    assert polled.run.heartbeat_at == FAKE_NOW


def test_a_resolved_conflict_is_continued_by_the_runner_when_the_turn_ends(tmp_path: Path) -> None:
    ide = idle_ide()
    git_fake = conflicting("a.py")
    git_fake.continue_outcomes = deque([Clean()])
    executor = RebaseExecutor(ide, git_fake)
    started = executor.start(ctx_of(tmp_path))
    ide.finish("thread-1")

    polled = executor.poll(ctx_of(tmp_path, run=started.run))

    assert git_fake.continued == [WORKTREE]
    assert polled == Finished(RebaseResult(outcome=Outcome.OK, base_sha=FETCHED), started.facts)


def test_a_conflict_after_the_turn_resends_with_one_more_round(tmp_path: Path) -> None:
    ide = idle_ide()
    git_fake = conflicting("a.py", "b.py")
    git_fake.continue_outcomes = deque([Conflict(("a.py",))])
    executor = RebaseExecutor(ide, git_fake)
    started = executor.start(ctx_of(tmp_path))
    ide.finish("thread-1")

    polled = executor.poll(ctx_of(tmp_path, run=started.run))

    assert isinstance(polled, Running)
    assert polled.run.rounds == 1
    assert polled.run.agent_run_id == "run-3"
    assert [sent.message for sent in ide.sent][-1] == conflict_message("main", ("a.py",))
    assert git_fake.aborted == []


def test_the_last_round_aborts_the_rebase_and_hands_the_files_to_a_human(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ide = idle_ide()
    git_fake = conflicting("a.py")
    git_fake.continue_outcomes = deque([Conflict(("a.py",))])
    executor = RebaseExecutor(ide, git_fake)
    started = executor.start(ctx_of(tmp_path))
    ide.finish("thread-1")
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)

    polled = executor.poll(ctx_of(tmp_path, run=started.run.model_copy(update={"rounds": 2})))

    assert isinstance(polled, Finished)
    assert isinstance(polled.report, RebaseResult)
    assert polled.report.outcome is Outcome.NEEDS_HUMAN
    assert polled.report.conflicted_files == ["a.py"]
    assert polled.report.questions is not None
    assert "a.py" in polled.report.questions
    assert git_fake.aborted == [WORKTREE]
    aborted = [r for r in caplog.records if r.getMessage() == "rebase aborted"]
    assert [vars(r)["count"] for r in aborted] == [1]


def test_re_attaching_during_a_rebase_commits_and_resends_nothing(tmp_path: Path) -> None:
    ide = idle_ide()
    ide.send("thread-1", "already sent")
    git_fake = conflicting("a.py")
    git_fake.in_progress = True
    executor = RebaseExecutor(ide, git_fake)
    sent_lease = lease_of(sent_at=FAKE_NOW, agent_run_id="run-2")

    started = executor.start(ctx_of(tmp_path, run=sent_lease))

    assert git_fake.committed == []
    assert len(ide.sent) == 1
    assert started.run.agent_run_id == "run-2"


def test_a_crash_after_the_send_adopts_the_turn_instead_of_sending_again(tmp_path: Path) -> None:
    ide = idle_ide()
    ide.send("thread-1", "sent before the crash")
    ide.finish("thread-1")
    executor = RebaseExecutor(ide, conflicting("a.py"))

    started = executor.start(ctx_of(tmp_path))

    assert len(ide.sent) == 1
    assert started.run.agent_run_id == "run-2"


def test_a_failed_agent_turn_is_a_run_error(tmp_path: Path) -> None:
    ide = idle_ide()
    executor = RebaseExecutor(ide, conflicting("a.py"))
    started = executor.start(ctx_of(tmp_path))
    ide.finish("thread-1", ThreadStatus.FAILED)

    assert executor.poll(ctx_of(tmp_path, run=started.run)) == RunError("agent run failed")


def test_a_vanished_thread_is_a_run_error(tmp_path: Path) -> None:
    ide = idle_ide()
    executor = RebaseExecutor(ide, conflicting("a.py"))
    started = executor.start(ctx_of(tmp_path))
    ide.states.clear()

    assert executor.poll(ctx_of(tmp_path, run=started.run)) == RunError("thread not found")


def test_a_rebase_that_is_no_longer_in_progress_is_a_run_error_not_a_guess(
    tmp_path: Path,
) -> None:
    ide = idle_ide()
    git_fake = conflicting("a.py")
    executor = RebaseExecutor(ide, git_fake)
    started = executor.start(ctx_of(tmp_path))
    git_fake.in_progress = False
    ide.finish("thread-1")

    assert executor.poll(ctx_of(tmp_path, run=started.run)) == RunError(
        "rebase no longer in progress"
    )
    assert git_fake.continued == []


def test_a_turn_that_ended_waiting_for_an_answer_is_still_settled_by_the_runner(
    tmp_path: Path,
) -> None:
    ide = idle_ide()
    git_fake = conflicting("a.py")
    git_fake.continue_outcomes = deque([Clean()])
    executor = RebaseExecutor(ide, git_fake)
    started = executor.start(ctx_of(tmp_path))
    ide.finish("thread-1", ThreadStatus.WAITING_FOR_ANSWER, "which side?")

    assert isinstance(executor.poll(ctx_of(tmp_path, run=started.run)), Finished)
    assert git_fake.continued == [WORKTREE]


@pytest.mark.parametrize(
    ("worktree", "thread_id"), [(None, "thread-1"), (WORKTREE, None), (None, None)]
)
def test_a_task_without_a_worktree_or_thread_cannot_be_prepared_or_started(
    tmp_path: Path, worktree: Path | None, thread_id: str | None
) -> None:
    executor = RebaseExecutor(idle_ide(), FakeSourceControl())
    ctx = ctx_of(tmp_path, worktree=worktree, thread_id=thread_id)

    with pytest.raises(StageSetupError):
        executor.prepare(ctx)
    with pytest.raises(StageSetupError):
        executor.start(ctx)


def test_the_workdir_is_the_task_worktree_and_cancel_only_logs(tmp_path: Path) -> None:
    executor = RebaseExecutor(idle_ide(), FakeSourceControl())

    assert executor.workdir(ctx_of(tmp_path)) == WORKTREE
    executor.cancel(ctx_of(tmp_path))


def test_the_executor_takes_the_source_control_port() -> None:
    source_control: SourceControl = FakeSourceControl()

    assert RebaseExecutor(idle_ide(), source_control).source_control is source_control


class RealRebase:
    def __init__(self, tmp_path: Path, max_attempts: int = 3) -> None:
        self.repos: Repos = make_repos(tmp_path)
        self.ide = FakeAgentIDE()
        self.ide.start_thread(Path("/repo"), "go", SPEC)
        self.ide.finish("thread-1")
        client = GitClient(PROGRAM, env=self.repos.env, timeout_seconds=30)
        self.executor = RebaseExecutor(self.ide, client)
        self.run_dir = tmp_path / "run"
        self.max_attempts = max_attempts

    def ctx(self, run: RunLease | None = None, base_sha: str | None = None) -> StageContext:
        return ctx_of(
            self.run_dir,
            run=run,
            worktree=self.repos.worktree,
            base_sha=base_sha,
            max_attempts=self.max_attempts,
        )

    def tip(self) -> str:
        return git(self.repos.worktree, self.repos.env, "rev-parse", "HEAD")


def test_real_git_conflict_is_resolved_by_the_agent_and_continued_by_the_runner(
    tmp_path: Path,
) -> None:
    world = RealRebase(tmp_path)
    make_conflict(world.repos)
    publish_base(world.repos)

    started = world.executor.start(world.ctx())
    assert world.repos.worktree.joinpath("a.txt").read_text(encoding="utf-8").startswith("<<<<<<<")
    (world.repos.worktree / "a.txt").write_text("resolved\ntwo\n", encoding="utf-8")
    git(world.repos.worktree, world.repos.env, "add", "a.txt")
    world.ide.finish("thread-1")
    polled = world.executor.poll(world.ctx(started.run, started.facts.base_sha))

    assert isinstance(polled, Finished)
    assert polled.report.outcome is Outcome.OK
    log = git(world.repos.worktree, world.repos.env, "log", "--format=%s", "-3")
    assert log.splitlines()[:2] == ["feat: branch edit", "feat: main edit"]
    assert git(world.repos.worktree, world.repos.env, "status", "--porcelain") == ""


def test_real_git_unresolved_conflict_aborts_after_the_rounds_and_keeps_the_branch(
    tmp_path: Path,
) -> None:
    world = RealRebase(tmp_path, max_attempts=2)
    make_conflict(world.repos)
    publish_base(world.repos)
    tip_before = world.tip()

    started = world.executor.start(world.ctx())
    run, base_sha = started.run, started.facts.base_sha
    results = []
    for _ in range(2):
        world.ide.finish("thread-1")
        polled = world.executor.poll(world.ctx(run, base_sha))
        results.append(polled)
        if isinstance(polled, Running):
            run = polled.run

    assert isinstance(results[0], Running)
    assert isinstance(results[1], Finished)
    assert isinstance(results[1].report, RebaseResult)
    assert results[1].report.outcome is Outcome.NEEDS_HUMAN
    assert results[1].report.conflicted_files == ["a.txt"]
    assert not GitClient(PROGRAM, env=world.repos.env, timeout_seconds=30).rebase_in_progress(
        world.repos.worktree
    )
    assert world.tip() == tip_before
    assert BRANCH in git(world.repos.checkout, world.repos.env, "branch", "--list", BRANCH)


def test_real_git_clean_base_move_rebases_without_a_turn(tmp_path: Path) -> None:
    world = RealRebase(tmp_path)
    other = tmp_path / "other"
    git(tmp_path, world.repos.env, "clone", str(world.repos.origin), str(other))
    commit_file(other, world.repos.env, "new.txt", "x\n", "feat: new")
    git(other, world.repos.env, "push", "origin", "main")

    started = world.executor.start(world.ctx())

    assert started.run.agent_run_id is None
    assert world.ide.sent == []
    assert (world.repos.worktree / "new.txt").is_file()


def test_conflict_turn_sent_logs_task_and_stage(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ctx = ctx_of(tmp_path)
    caplog.set_level(logging.INFO, logger=RUN_LOGGER_NAME)

    RebaseExecutor(idle_ide(), conflicting("a.py")).start(ctx)

    sent = [r for r in caplog.records if r.getMessage() == "turn sent"]
    assert len(sent) == 1
    fields = vars(sent[0])
    assert fields["task_id"] == "T-0001"
    assert fields["stage"] == STAGE.name
    assert fields["attempt"] == ctx.task.attempt
    assert fields["thread_id"] == "thread-1"
