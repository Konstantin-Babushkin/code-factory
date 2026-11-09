import logging
from pathlib import Path

from code_factory.models import (
    AgentChoice,
    FactoryConfig,
    RunFacts,
    RunLease,
    Task,
    ThreadSpec,
    ThreadState,
)
from code_factory.ports import AgentIDE, ThreadBranchTaken, ThreadNotFound
from code_factory.stages.agent_run import (
    ERROR_NO_REPORT_AFTER_NUDGE,
    ERROR_RUN_FAILED,
    ERROR_THREAD_GONE,
    TurnState,
    adopt_latest_run,
    nudge_message,
    question_report,
    read_baseline,
    read_report,
    send_turn,
    thread_facts,
    turn_state,
)
from code_factory.stages.registry import (
    Finished,
    PollResult,
    RunError,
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
        try:
            state = self.ide.show(thread_id)
        except ThreadNotFound:
            logger.warning(ERROR_THREAD_GONE, extra=self._log_extra(ctx, thread_id, None))
            return RunError(ERROR_THREAD_GONE)
        facts = thread_facts(state)
        run = adopt_latest_run(ctx.run, state)
        running = Running(run.model_copy(update={"heartbeat_at": state.last_activity}), facts)
        if run.agent_run_id is None:
            return running
        match turn_state(state, run.agent_run_id):
            case TurnState.NOT_STARTED | TurnState.BUSY:
                return running
            case TurnState.FAILED:
                logger.warning(
                    ERROR_RUN_FAILED, extra=self._log_extra(ctx, thread_id, run.agent_run_id)
                )
                return RunError(ERROR_RUN_FAILED)
            case TurnState.WAITING:
                report = read_report(ctx.run_dir, ctx.stage)
                return Finished(question_report(report, state), facts)
            case TurnState.FINISHED:
                return self._settle_idle_turn(ctx, thread_id, running, facts)

    def _settle_idle_turn(
        self, ctx: StageContext, thread_id: str, running: Running, facts: RunFacts
    ) -> PollResult:
        report = read_report(ctx.run_dir, ctx.stage)
        if report is not None:
            return Finished(report, facts)
        extra = self._log_extra(ctx, thread_id, running.run.agent_run_id)
        if running.run.nudged:
            logger.warning(ERROR_NO_REPORT_AFTER_NUDGE, extra=extra)
            return RunError(ERROR_NO_REPORT_AFTER_NUDGE)
        receipt = self.ide.send(thread_id, nudge_message(ctx.task.id, ctx.stage.name))
        logger.info("nudge sent", extra={**extra, "agent_run_id": receipt.run_id})
        nudged = running.run.model_copy(update={"agent_run_id": receipt.run_id, "nudged": True})
        return Running(nudged, facts)

    def cancel(self, ctx: StageContext) -> None:
        logger.warning(
            "agent ide has no interrupt",
            extra={"task_id": ctx.task.id, "stage": ctx.stage.name, "run_id": ctx.run.id},
        )

    def workdir(self, ctx: StageContext) -> Path | None:
        return ctx.task.worktree
