import json
import logging
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import fakes
import pytest
from factories import make_task
from fakes import FAKE_NOW, FakeAgentIDE, FakeSourceControl
from tick_harness import (
    BRANCH,
    E2E_LOG,
    IMPLEMENTATION,
    SPEC,
    VERDICT,
    VERIFY_LOG,
    Rig,
    rig_for,
)

from code_factory.models import (
    AgentChoice,
    FactoryConfig,
    Outcome,
    RunFacts,
    RunLease,
    RunSession,
    StageSpec,
    T3Config,
    TargetConfig,
    Task,
    ThreadStatus,
    VerifierConfig,
)
from code_factory.pipeline import default_pipeline
from code_factory.ports import SourceControlError, ThreadOnWrongBranch
from code_factory.reports import REPORT_FILE
from code_factory.stages.agent import AgentExecutor, session_branch
from code_factory.stages.agent_run import ERROR_RUN_FAILED, ERROR_THREAD_GONE
from code_factory.stages.registry import (
    Finished,
    RunError,
    Running,
    StageContext,
    StageSetupError,
)
from code_factory.status import Status

CHECKOUT = Path("/repo")
RUN_DIR = "05-ai_review"
VERIFIER_BRANCH = f"{BRANCH}-{RUN_DIR}"
IMPLEMENTER = T3Config(provider="claudeAgent", model="claude-opus-5-5")
VERIFIER = VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5")
MESSAGE = "review the diff"


def stage_named(name: str) -> StageSpec:
    return next(stage for stage in default_pipeline().stages if stage.name == name)


VERIFY_REVIEW = stage_named("ai_review")
IMPLEMENT = stage_named("implement")


def config_of(
    *, t3: T3Config | None = IMPLEMENTER, verifier: VerifierConfig | None = VERIFIER
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git", checkout=CHECKOUT),
        t3=t3,
        verifier=verifier,
    )


def task_of(*, branch: str | None = BRANCH) -> Task:
    task = make_task(Status.RUNNING, stage="ai_review")
    return task.model_copy(update={"thread_id": "task-thread", "branch": branch})


def lease_of(**fields: object) -> RunLease:
    return RunLease(id="ai_review:1", run_dir=RUN_DIR, **fields)  # type: ignore[arg-type]


def ctx_of(
    run_dir: Path,
    *,
    run: RunLease | None = None,
    config: FactoryConfig | None = None,
    task: Task | None = None,
    stage: StageSpec = VERIFY_REVIEW,
) -> StageContext:
    return StageContext(
        task=task or task_of(),
        stage=stage,
        run=run or lease_of(),
        run_dir=run_dir,
        message=MESSAGE,
        config=config or config_of(),
        now=FAKE_NOW,
    )


def session_worktree() -> Path:
    return fakes.FAKE_WORKTREES_ROOT / VERIFIER_BRANCH.replace("/", "-")


@dataclass
class Rigging:
    ide: FakeAgentIDE
    source_control: FakeSourceControl

    def executor(self) -> AgentExecutor:
        return AgentExecutor(self.ide, self.source_control)


def rigging() -> Rigging:
    return Rigging(FakeAgentIDE(), FakeSourceControl())


def write_verdict(run_dir: Path, body: dict[str, object] | None = None) -> None:
    (run_dir / REPORT_FILE).write_text(json.dumps(body or VERDICT), encoding="utf-8")


def started_verifier(rig: Rigging, run_dir: Path) -> tuple[StageContext, str]:
    started = rig.executor().start(ctx_of(run_dir))
    assert started.run.session is not None
    return ctx_of(run_dir, run=started.run), started.run.session.thread_id


def test_session_branch_is_the_task_branch_plus_the_run_dir() -> None:
    assert session_branch(task_of(), lease_of()) == VERIFIER_BRANCH


def test_start_runs_the_verifier_in_a_fresh_thread_on_the_verifier_model(tmp_path: Path) -> None:
    rig = rigging()

    started = rig.executor().start(ctx_of(tmp_path))

    [thread] = rig.ide.started
    assert thread.checkout == CHECKOUT
    assert thread.message == MESSAGE
    assert thread.spec.branch == VERIFIER_BRANCH
    assert thread.spec.worktree_base == BRANCH
    assert thread.spec.agent == AgentChoice("claudeAgent", "claude-sonnet-5-5")
    assert thread.spec.title == "0001 ai_review session · Sample task"
    assert started.run.session == RunSession(
        thread_id="thread-1", branch=VERIFIER_BRANCH, worktree=session_worktree()
    )
    assert started.run.agent_run_id == "run-1"


def test_start_leaves_the_task_thread_branch_and_worktree_untouched(tmp_path: Path) -> None:
    started = rigging().executor().start(ctx_of(tmp_path))

    assert started.facts == RunFacts()
    assert started.facts.thread_id is None


def test_start_adopts_the_verifier_thread_that_already_exists(tmp_path: Path) -> None:
    rig = rigging()
    ctx = ctx_of(tmp_path)
    first = rig.executor().start(ctx)

    again = rig.executor().start(ctx)

    assert len(rig.ide.started) == 1
    assert again.run.session == first.run.session


def test_start_refuses_to_adopt_a_verifier_thread_on_another_branch(tmp_path: Path) -> None:
    rig = rigging()
    rig.ide.threads[VERIFIER_BRANCH] = "thread-9"
    rig.ide.states["thread-9"] = deque(
        [fakes.thread_state("thread-9", ThreadStatus.IDLE, branch="cf/unrelated")]
    )

    with pytest.raises(ThreadOnWrongBranch, match="cf/unrelated"):
        rig.executor().start(ctx_of(tmp_path))

    assert rig.ide.started == []
    assert rig.ide.sent == []


def test_start_adopts_a_thread_created_between_find_and_start(tmp_path: Path) -> None:
    @dataclass
    class BlindIDE(FakeAgentIDE):
        def find_thread(self, checkout: Path, branch: str, task_id: str) -> str | None:
            del checkout, branch, task_id
            return None

    ide = BlindIDE()
    executor = AgentExecutor(ide, FakeSourceControl())
    first = executor.start(ctx_of(tmp_path))

    again = executor.start(ctx_of(tmp_path))

    assert again.run.session == first.run.session
    assert len(ide.started) == 1


def test_a_run_dir_keeps_two_verify_runs_on_separate_branches(tmp_path: Path) -> None:
    rig = rigging()
    rig.executor().start(ctx_of(tmp_path))

    second = rig.executor().start(
        ctx_of(tmp_path, run=RunLease(id="ai_review:2", run_dir="07-ai_review"))
    )

    assert second.run.session is not None
    assert second.run.session.branch == f"{BRANCH}-07-ai_review"
    assert len(rig.ide.started) == 2


def test_poll_keeps_running_and_records_the_session_worktree(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    no_worktree = ctx.run.model_copy(
        update={"session": RunSession(thread_id=thread_id, branch=VERIFIER_BRANCH)}
    )

    result = rig.executor().poll(ctx_of(tmp_path, run=no_worktree))

    assert isinstance(result, Running)
    assert result.run.session == RunSession(
        thread_id=thread_id, branch=VERIFIER_BRANCH, worktree=session_worktree()
    )
    assert result.facts == RunFacts()
    assert rig.source_control.cleaned == []


def test_a_valid_verdict_finishes_and_removes_the_verifier_worktree(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_verdict(tmp_path)

    result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.OK
    assert result.facts == RunFacts()
    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), VERIFIER_BRANCH)]


def test_an_ok_verdict_with_goal_met_false_is_not_a_finished_ok(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_verdict(tmp_path, {**VERDICT, "goal_met": False})

    result = rig.executor().poll(ctx)

    assert not isinstance(result, Finished)


def test_a_failed_cleanup_logs_and_never_blocks_the_verdict(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_verdict(tmp_path)
    rig.source_control.error = SourceControlError("clean up", "worktree is locked")

    with caplog.at_level(logging.WARNING, logger="code_factory.stages.agent"):
        result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    [record] = [r for r in caplog.records if r.message == "session worktree left behind"]
    assert getattr(record, "branch") == VERIFIER_BRANCH  # noqa: B009
    assert getattr(record, "path") == str(session_worktree())  # noqa: B009


@pytest.mark.parametrize("hostile", ["main", BRANCH, f"main-{RUN_DIR}"])
def test_a_session_branch_the_runner_did_not_choose_is_left_behind(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, hostile: str
) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    assert ctx.run.session is not None
    session = ctx.run.session.model_copy(update={"branch": hostile})
    ctx = ctx_of(tmp_path, run=ctx.run.model_copy(update={"session": session}))
    rig.ide.finish(thread_id)
    write_verdict(tmp_path)

    with caplog.at_level(logging.WARNING, logger="code_factory.stages.agent"):
        result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    assert rig.source_control.cleaned == []
    [record] = [r for r in caplog.records if r.message == "session worktree left behind"]
    assert "branch guard" in getattr(record, "reason")  # noqa: B009


def test_a_failed_agent_run_is_a_run_error_and_releases_the_session(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id, ThreadStatus.FAILED)

    result = rig.executor().poll(ctx)

    assert result == RunError(ERROR_RUN_FAILED)
    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), VERIFIER_BRANCH)]


def test_a_vanished_verifier_thread_is_a_run_error_and_releases_the_session(
    tmp_path: Path,
) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    del rig.ide.states[thread_id]

    result = rig.executor().poll(ctx)

    assert result == RunError(ERROR_THREAD_GONE)
    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), VERIFIER_BRANCH)]


def test_a_question_from_the_verifier_finishes_and_releases_the_session(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id, ThreadStatus.WAITING_FOR_ANSWER, "Which cap?")

    result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.QUESTIONS
    assert len(rig.source_control.cleaned) == 1


def test_cancel_releases_the_session(tmp_path: Path) -> None:
    rig = rigging()
    ctx, _ = started_verifier(rig, tmp_path)

    rig.executor().cancel(ctx)

    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), VERIFIER_BRANCH)]


def test_a_second_poll_after_a_crash_finishes_again_and_tolerates_the_gone_worktree(
    tmp_path: Path,
) -> None:
    rig = rigging()
    ctx, thread_id = started_verifier(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_verdict(tmp_path)
    executor = rig.executor()

    first = executor.poll(ctx)
    second = executor.poll(ctx)

    assert isinstance(first, Finished)
    assert isinstance(second, Finished)
    assert first.report.model_dump() == second.report.model_dump()


def test_poll_without_a_session_is_a_run_error(tmp_path: Path) -> None:
    result = rigging().executor().poll(ctx_of(tmp_path, run=lease_of(sent_at=FAKE_NOW)))

    assert isinstance(result, RunError)
    assert "session" in result.error


def test_prepare_refuses_a_missing_verifier_config(tmp_path: Path) -> None:
    ctx = ctx_of(tmp_path, config=config_of(verifier=None))

    with pytest.raises(StageSetupError, match="verifier"):
        rigging().executor().prepare(ctx)


def test_prepare_refuses_the_implementer_model_as_verifier(tmp_path: Path) -> None:
    same = VerifierConfig(provider=IMPLEMENTER.provider, model=IMPLEMENTER.model)
    ctx = ctx_of(tmp_path, config=config_of(verifier=same))

    with pytest.raises(StageSetupError, match="same as t3"):
        rigging().executor().prepare(ctx)


def test_prepare_accepts_the_same_provider_on_another_model(tmp_path: Path) -> None:
    intent = rigging().executor().prepare(ctx_of(tmp_path))

    assert intent.baseline_run_id is None


def test_prepare_refuses_a_task_without_a_branch(tmp_path: Path) -> None:
    ctx = ctx_of(tmp_path, task=task_of(branch=None))

    with pytest.raises(StageSetupError, match="branch"):
        rigging().executor().prepare(ctx)


def test_start_refuses_a_config_that_changed_to_the_implementer_model(tmp_path: Path) -> None:
    rig = rigging()
    same = VerifierConfig(provider=IMPLEMENTER.provider, model=IMPLEMENTER.model)

    with pytest.raises(StageSetupError):
        rig.executor().start(ctx_of(tmp_path, config=config_of(verifier=same)))

    assert rig.ide.started == []


def test_workdir_is_the_session_worktree(tmp_path: Path) -> None:
    rig = rigging()
    ctx, _ = started_verifier(rig, tmp_path)

    assert rig.executor().workdir(ctx) == session_worktree()
    assert rig.executor().workdir(ctx_of(tmp_path)) is None


def test_a_non_verifier_stage_still_uses_the_task_thread(tmp_path: Path) -> None:
    rig = rigging()
    first_turn = task_of().model_copy(update={"thread_id": None})

    started = rig.executor().start(ctx_of(tmp_path, stage=IMPLEMENT, task=first_turn))

    assert started.facts.thread_id == "thread-1"
    assert started.run.session is None


def test_a_verifier_run_never_changes_the_task_thread_and_a_task_run_has_no_session(
    tmp_path: Path,
) -> None:
    rig = rigging()
    verifier_start = rig.executor().start(ctx_of(tmp_path))
    task_start = rig.executor().start(
        ctx_of(tmp_path, stage=IMPLEMENT, task=task_of().model_copy(update={"thread_id": None}))
    )

    assert (verifier_start.facts.thread_id, verifier_start.run.session is not None) == (None, True)
    assert (task_start.facts.thread_id is not None, task_start.run.session) == (True, None)


def test_end_to_end_with_fakes_the_second_thread_gives_the_verdict(tmp_path: Path) -> None:
    rig = rigging_tick(tmp_path)

    rig.tick()
    dispatched = rig.task()

    assert dispatched.status is Status.RUNNING
    assert dispatched.thread_id == "thread-1"
    [verifier_thread] = rig.ide.started
    assert verifier_thread.spec.agent == AgentChoice("claudeAgent", "claude-sonnet-5-5")
    assert verifier_thread.spec.worktree_base == BRANCH
    assert dispatched.run is not None
    assert dispatched.run.session is not None
    assert dispatched.run.session.thread_id == "thread-2"

    rig.ide.finish("thread-2")
    rig.write_report(VERDICT)
    rig.tick()
    done = rig.task()

    assert done.thread_id == "thread-1"
    assert done.worktree == dispatched.worktree
    assert done.stage == "acceptance_run"
    assert done.run is not None
    assert done.run.session is not None
    assert done.run.session.thread_id == "thread-3"
    assert [branch for _, _, branch in rig.source_control.cleaned] == [
        dispatched.run.session.branch
    ]
    assert rig.artifact("verdict")["goal_met"] is True
    assert rig.ide.sent == []


def rigging_tick(tmp_path: Path) -> Rig:
    rig = rig_for(tmp_path)
    rig.configure(t3=IMPLEMENTER, verifier=VERIFIER)
    rig.seed(
        "ai_review",
        artifacts={
            "spec": SPEC,
            "implementation": IMPLEMENTATION,
            "verify_log": VERIFY_LOG,
            "e2e_log": E2E_LOG,
        },
        changes={"branch": BRANCH},
    )
    return rig
