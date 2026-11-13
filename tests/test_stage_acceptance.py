import json
import logging
from dataclasses import dataclass
from pathlib import Path

import fakes
import pytest
from factories import make_task
from fakes import FAKE_NOW, FakeAgentIDE, FakeSourceControl
from tick_harness import BRANCH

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
    VerifierConfig,
)
from code_factory.pipeline import default_pipeline
from code_factory.ports import SourceControlError
from code_factory.reports import REPORT_FILE
from code_factory.stages.agent import AgentExecutor, session_branch
from code_factory.stages.registry import Finished, StageContext, StageSetupError
from code_factory.status import Status

CHECKOUT = Path("/repo")
RUN_DIR = "08-acceptance_run"
ACCEPTANCE_BRANCH = f"{BRANCH}-{RUN_DIR}"
IMPLEMENTER = T3Config(provider="claudeAgent", model="claude-opus-5-5")
SAME_AS_IMPLEMENTER = VerifierConfig(provider=IMPLEMENTER.provider, model=IMPLEMENTER.model)
MESSAGE = "run the acceptance checks"
CASE = "1. cap | ran: uv run pytest -q | expected: exit 0 | observed: 3 passed | pass"
PASSED = {"outcome": "ok", "cases": [CASE], "all_passed": True}


def stage_named(name: str) -> StageSpec:
    return next(stage for stage in default_pipeline().stages if stage.name == name)


ACCEPTANCE_RUN = stage_named("acceptance_run")


def config_of(
    *, t3: T3Config | None = IMPLEMENTER, verifier: VerifierConfig | None = None
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git", checkout=CHECKOUT),
        t3=t3,
        verifier=verifier,
    )


def task_of(*, branch: str | None = BRANCH) -> Task:
    task = make_task(Status.RUNNING, stage="acceptance_run")
    return task.model_copy(update={"thread_id": "task-thread", "branch": branch})


def lease_of(**fields: object) -> RunLease:
    return RunLease(id="acceptance_run:1", run_dir=RUN_DIR, **fields)  # type: ignore[arg-type]


def ctx_of(
    run_dir: Path,
    *,
    run: RunLease | None = None,
    config: FactoryConfig | None = None,
    task: Task | None = None,
) -> StageContext:
    return StageContext(
        task=task or task_of(),
        stage=ACCEPTANCE_RUN,
        run=run or lease_of(),
        run_dir=run_dir,
        message=MESSAGE,
        config=config or config_of(),
        now=FAKE_NOW,
    )


def session_worktree() -> Path:
    return fakes.FAKE_WORKTREES_ROOT / ACCEPTANCE_BRANCH.replace("/", "-")


@dataclass
class Rigging:
    ide: FakeAgentIDE
    source_control: FakeSourceControl

    def executor(self) -> AgentExecutor:
        return AgentExecutor(self.ide, self.source_control)


def rigging() -> Rigging:
    return Rigging(FakeAgentIDE(), FakeSourceControl())


def started_session(rig: Rigging, run_dir: Path) -> tuple[StageContext, str]:
    started = rig.executor().start(ctx_of(run_dir))
    assert started.run.session is not None
    return ctx_of(run_dir, run=started.run), started.run.session.thread_id


def write_report(run_dir: Path, body: dict[str, object]) -> None:
    (run_dir / REPORT_FILE).write_text(json.dumps(body), encoding="utf-8")


def test_session_branch_is_the_task_branch_plus_the_run_dir() -> None:
    assert session_branch(task_of(), lease_of()) == ACCEPTANCE_BRANCH


def test_start_runs_in_a_fresh_thread_on_the_implementer_model(tmp_path: Path) -> None:
    rig = rigging()

    started = rig.executor().start(ctx_of(tmp_path))

    [thread] = rig.ide.started
    assert thread.spec.branch == ACCEPTANCE_BRANCH
    assert thread.spec.worktree_base == BRANCH
    assert thread.spec.agent == AgentChoice("claudeAgent", "claude-opus-5-5")
    assert thread.spec.title == "0001 acceptance_run session · Sample task"
    assert started.run.session == RunSession(
        thread_id="thread-1", branch=ACCEPTANCE_BRANCH, worktree=session_worktree()
    )


def test_start_never_runs_on_the_verifier_model(tmp_path: Path) -> None:
    other = VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5")
    rig = rigging()

    rig.executor().start(ctx_of(tmp_path, config=config_of(verifier=other)))

    assert rig.ide.started[0].spec.agent == AgentChoice("claudeAgent", "claude-opus-5-5")


def test_start_without_a_t3_block_uses_the_project_default_model(tmp_path: Path) -> None:
    rig = rigging()

    rig.executor().start(ctx_of(tmp_path, config=config_of(t3=None)))

    assert rig.ide.started[0].spec.agent is None


def test_start_leaves_the_task_thread_untouched(tmp_path: Path) -> None:
    rig = rigging()

    started = rig.executor().start(ctx_of(tmp_path))

    assert started.facts == RunFacts()
    assert rig.ide.sent == []


def test_start_adopts_the_session_thread_that_already_exists(tmp_path: Path) -> None:
    rig = rigging()
    first = rig.executor().start(ctx_of(tmp_path))

    again = rig.executor().start(ctx_of(tmp_path))

    assert len(rig.ide.started) == 1
    assert again.run.session == first.run.session


def test_a_valid_report_finishes_and_removes_the_session_worktree(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_session(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_report(tmp_path, PASSED)

    result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.OK
    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), ACCEPTANCE_BRANCH)]


def test_an_ok_report_with_all_passed_false_is_not_a_finished_ok(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_session(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_report(tmp_path, {**PASSED, "all_passed": False})

    result = rig.executor().poll(ctx)

    assert not isinstance(result, Finished)


def test_a_fail_report_finishes_with_the_case_lines(tmp_path: Path) -> None:
    rig = rigging()
    ctx, thread_id = started_session(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_report(tmp_path, {"outcome": "fail", "cases": ["1. x | fail"], "all_passed": False})

    result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.FAIL


def test_a_failed_cleanup_logs_the_branch_and_never_blocks_the_report(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rigging()
    ctx, thread_id = started_session(rig, tmp_path)
    rig.ide.finish(thread_id)
    write_report(tmp_path, PASSED)
    rig.source_control.error = SourceControlError("clean up", "worktree is locked")

    with caplog.at_level(logging.WARNING, logger="code_factory.stages.agent"):
        result = rig.executor().poll(ctx)

    assert isinstance(result, Finished)
    [record] = [r for r in caplog.records if r.message == "session worktree left behind"]
    assert getattr(record, "branch") == ACCEPTANCE_BRANCH  # noqa: B009
    assert getattr(record, "stage") == "acceptance_run"  # noqa: B009


def test_cancel_releases_the_session(tmp_path: Path) -> None:
    rig = rigging()
    ctx, _ = started_session(rig, tmp_path)

    rig.executor().cancel(ctx)

    assert rig.source_control.cleaned == [(CHECKOUT, session_worktree(), ACCEPTANCE_BRANCH)]


def test_workdir_is_the_session_worktree(tmp_path: Path) -> None:
    rig = rigging()
    ctx, _ = started_session(rig, tmp_path)

    assert rig.executor().workdir(ctx) == session_worktree()
    assert rig.executor().workdir(ctx_of(tmp_path)) is None


def test_prepare_needs_no_verifier_block(tmp_path: Path) -> None:
    intent = rigging().executor().prepare(ctx_of(tmp_path))

    assert intent.baseline_run_id is None


def test_prepare_and_start_work_when_the_verifier_equals_the_implementer(tmp_path: Path) -> None:
    rig = rigging()
    ctx = ctx_of(tmp_path, config=config_of(verifier=SAME_AS_IMPLEMENTER))

    rig.executor().prepare(ctx)
    rig.executor().start(ctx)

    assert len(rig.ide.started) == 1


def test_prepare_refuses_a_task_without_a_branch(tmp_path: Path) -> None:
    ctx = ctx_of(tmp_path, task=task_of(branch=None))

    with pytest.raises(StageSetupError, match="branch"):
        rigging().executor().prepare(ctx)
