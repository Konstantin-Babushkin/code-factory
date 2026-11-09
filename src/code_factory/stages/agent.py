import logging
from pathlib import Path

from pydantic import ValidationError

from code_factory.models import (
    AgentChoice,
    FactoryConfig,
    RunFacts,
    RunLease,
    Task,
    ThreadSpec,
    ThreadState,
    ThreadStatus,
)
from code_factory.ports import AgentIDE, ThreadBranchTaken
from code_factory.reports import REPORT_FILE, StageReport, report_model_for
from code_factory.stages.agent_run import read_baseline, send_turn
from code_factory.stages.registry import (
    Finished,
    PollResult,
    RunIntent,
    Running,
    StageContext,
    StageSetupError,
    Started,
)

logger = logging.getLogger(__name__)


def task_branch(task: Task) -> str:
    return f"cf/{task.id}-{task.slug}"


def thread_spec(task: Task, config: FactoryConfig) -> ThreadSpec:
    branch = task_branch(task)
    agent = AgentChoice(config.t3.provider, config.t3.model) if config.t3 else None
    return ThreadSpec(
        title=f"{branch} {task.title}", worktree_base=task.base_ref, branch=branch, agent=agent
    )


def checkout_of(ctx: StageContext) -> Path:
    checkout = ctx.config.target.checkout
    if checkout is None:
        raise StageSetupError(ctx.stage.name, "target.checkout is not set; run init --checkout")
    return checkout


def read_report(ctx: StageContext) -> StageReport | None:
    path = ctx.run_dir / REPORT_FILE
    if not path.is_file():
        return None
    try:
        return report_model_for(ctx.stage).model_validate_json(path.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, ValidationError:
        logger.warning(
            "report invalid",
            extra={"task_id": ctx.task.id, "stage": ctx.stage.name, "run_id": ctx.run.id},
        )
        return None


def facts_of(state: ThreadState) -> RunFacts:
    return RunFacts(worktree=state.worktree_path)


class AgentExecutor:
    def __init__(self, ide: AgentIDE) -> None:
        self.ide = ide

    def prepare(self, ctx: StageContext) -> RunIntent:
        checkout_of(ctx)
        return RunIntent(baseline_run_id=read_baseline(self.ide, ctx.task.thread_id))

    def start(self, ctx: StageContext) -> Started:
        if ctx.task.thread_id is None:
            return self._start_first_turn(ctx)
        thread_id = ctx.task.thread_id
        run = send_turn(self.ide, thread_id, ctx.run, ctx.message)
        return self._started(ctx, thread_id, run, self.ide.show(thread_id))

    def _start_first_turn(self, ctx: StageContext) -> Started:
        checkout = checkout_of(ctx)
        branch = task_branch(ctx.task)
        found = self.ide.find_thread(checkout, branch)
        if found is not None:
            return self._adopt_thread(ctx, found)
        try:
            started = self.ide.start_thread(
                checkout, ctx.message, thread_spec(ctx.task, ctx.config)
            )
        except ThreadBranchTaken as taken:
            return self._adopt_thread(ctx, taken.thread_id)
        logger.info(
            "thread started",
            extra=self._log_extra(ctx, started.thread_id, started.run_id),
        )
        run = ctx.run.model_copy(update={"agent_run_id": started.run_id})
        return self._started(ctx, started.thread_id, run, self.ide.show(started.thread_id))

    def _adopt_thread(self, ctx: StageContext, thread_id: str) -> Started:
        state = self.ide.show(thread_id)
        logger.info("thread adopted", extra=self._log_extra(ctx, thread_id, state.latest_run_id))
        run = ctx.run.model_copy(update={"agent_run_id": state.latest_run_id})
        return self._started(ctx, thread_id, run, state)

    def _started(
        self, ctx: StageContext, thread_id: str, run: RunLease, state: ThreadState
    ) -> Started:
        run = run.model_copy(update={"heartbeat_at": state.last_activity})
        facts = RunFacts(
            thread_id=thread_id, branch=task_branch(ctx.task), worktree=state.worktree_path
        )
        return Started(run, facts)

    def _log_extra(
        self, ctx: StageContext, thread_id: str, agent_run_id: str | None
    ) -> dict[str, str | None]:
        return {
            "task_id": ctx.task.id,
            "stage": ctx.stage.name,
            "run_id": ctx.run.id,
            "thread_id": thread_id,
            "agent_run_id": agent_run_id,
        }

    def poll(self, ctx: StageContext) -> PollResult:
        thread_id = ctx.task.thread_id
        if thread_id is None:
            return Running(ctx.run, RunFacts())
        state = self.ide.show(thread_id)
        facts = facts_of(state)
        is_run_finished = (
            state.status is ThreadStatus.IDLE
            and ctx.run.agent_run_id is not None
            and state.latest_run_id == ctx.run.agent_run_id
        )
        report = read_report(ctx) if is_run_finished else None
        if report is not None:
            return Finished(report, facts)
        return Running(ctx.run.model_copy(update={"heartbeat_at": state.last_activity}), facts)

    def cancel(self, ctx: StageContext) -> None:
        logger.warning(
            "agent ide has no interrupt",
            extra={"task_id": ctx.task.id, "stage": ctx.stage.name, "run_id": ctx.run.id},
        )

    def workdir(self, ctx: StageContext) -> Path | None:
        return ctx.task.worktree
