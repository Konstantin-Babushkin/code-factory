import logging
from pathlib import Path

from code_factory.models import (
    AgentChoice,
    FactoryConfig,
    Outcome,
    RunFacts,
    RunLease,
    RunSession,
    StageSpec,
    Task,
    ThreadSpec,
    ThreadState,
    session_title,
    thread_title,
)
from code_factory.ports import (
    AgentIDE,
    SourceControl,
    SourceControlError,
    ThreadBranchTaken,
    ThreadNotFound,
    ThreadOnWrongBranch,
)
from code_factory.reports import StageReport
from code_factory.stages.agent_run import (
    ERROR_NO_REPORT_AFTER_NUDGE,
    ERROR_RUN_FAILED,
    ERROR_SESSION_MISSING,
    ERROR_THREAD_GONE,
    TurnState,
    adopt_latest_run,
    is_settled,
    log_context_of,
    nudge_message,
    question_report,
    read_baseline,
    read_report,
    send_turn,
    thread_facts,
    turn_state,
)
from code_factory.stages.branches import checked_session_branch, task_branch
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


def thread_spec(task: Task, config: FactoryConfig, stage_name: str) -> ThreadSpec:
    agent = AgentChoice(config.t3.provider, config.t3.model) if config.t3 else None
    return ThreadSpec(
        title=thread_title(task.id, stage_name, task.title, is_failed=False),
        worktree_base=task.base_ref,
        branch=task_branch(task),
        task_id=task.id,
        agent=agent,
    )


def runs_in_session(stage: StageSpec) -> bool:
    return stage.verifier or stage.acceptance


def session_branch(task: Task, run: RunLease) -> str:
    assert task.branch is not None, "prepare refuses a session stage on a task without a branch"
    return f"{task.branch}-{run.run_dir}"


def verifier_agent(ctx: StageContext) -> AgentChoice:
    verifier = ctx.config.verifier
    if verifier is None:
        raise StageSetupError(
            ctx.stage.name, "verifier is not set in factory.yaml (verifier: {provider, model})"
        )
    implementer = ctx.config.t3
    if implementer is not None and (implementer.provider, implementer.model) == (
        verifier.provider,
        verifier.model,
    ):
        raise StageSetupError(
            ctx.stage.name,
            f"verifier {verifier.provider}/{verifier.model} is the same as t3; "
            "the verifier must run on a different provider or model",
        )
    return AgentChoice(verifier.provider, verifier.model)


def session_agent(ctx: StageContext) -> AgentChoice | None:
    if ctx.stage.verifier:
        return verifier_agent(ctx)
    implementer = ctx.config.t3
    return AgentChoice(implementer.provider, implementer.model) if implementer else None


def checkout_of(ctx: StageContext) -> Path:
    checkout = ctx.config.target.checkout
    if checkout is None:
        raise StageSetupError(ctx.stage.name, "target.checkout is not set; run init --checkout")
    return checkout


class AgentExecutor:
    def __init__(self, ide: AgentIDE, source_control: SourceControl) -> None:
        self.ide = ide
        self.source_control = source_control

    def prepare(self, ctx: StageContext) -> RunIntent:
        checkout_of(ctx)
        if runs_in_session(ctx.stage):
            if ctx.stage.verifier:
                verifier_agent(ctx)
            if ctx.task.branch is None:
                raise StageSetupError(ctx.stage.name, "the task has no branch to run against")
            return RunIntent()
        return RunIntent(baseline_run_id=read_baseline(self.ide, ctx.task.thread_id))

    def start(self, ctx: StageContext) -> Started:
        if runs_in_session(ctx.stage):
            return self._start_session(ctx)
        if ctx.task.thread_id is None:
            return self._start_first_turn(ctx)
        thread_id = ctx.task.thread_id
        run = send_turn(self.ide, thread_id, ctx.run, ctx.message, log_context_of(ctx))
        return self._started(ctx, thread_id, run, self.ide.show(thread_id))

    def _start_first_turn(self, ctx: StageContext) -> Started:
        checkout = checkout_of(ctx)
        branch = task_branch(ctx.task)
        found = self.ide.find_thread(checkout, branch, ctx.task.id)
        if found is not None:
            return self._adopt_thread(ctx, found)
        try:
            started = self.ide.start_thread(
                checkout, ctx.message, thread_spec(ctx.task, ctx.config, ctx.stage.name)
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
        self._require_branch(ctx, state, task_branch(ctx.task))
        logger.info("thread adopted", extra=self._log_extra(ctx, thread_id, state.latest_run_id))
        run = ctx.run.model_copy(update={"agent_run_id": state.latest_run_id})
        return self._started(ctx, thread_id, run, state)

    def _require_branch(self, ctx: StageContext, state: ThreadState, expected: str) -> None:
        if state.branch == expected:
            return
        logger.warning(
            "thread on another branch not adopted",
            extra={
                **self._log_extra(ctx, state.thread_id, state.latest_run_id),
                "branch": expected,
            },
        )
        raise ThreadOnWrongBranch(state.thread_id, state.branch, expected)

    def _started(
        self, ctx: StageContext, thread_id: str, run: RunLease, state: ThreadState
    ) -> Started:
        run = run.model_copy(update={"heartbeat_at": state.last_activity})
        facts = RunFacts(
            thread_id=thread_id, branch=task_branch(ctx.task), worktree=state.worktree_path
        )
        return Started(run, facts)

    def _log_extra(
        self, ctx: StageContext, thread_id: str | None, agent_run_id: str | None
    ) -> dict[str, str | int | None]:
        return {
            "task_id": ctx.task.id,
            "stage": ctx.stage.name,
            "attempt": ctx.task.attempt,
            "run_id": ctx.run.id,
            "thread_id": thread_id,
            "agent_run_id": agent_run_id,
        }

    def _start_session(self, ctx: StageContext) -> Started:
        agent = session_agent(ctx)
        checkout = checkout_of(ctx)
        assert ctx.task.branch is not None, "prepare refuses a task without a branch"
        branch = session_branch(ctx.task, ctx.run)
        found = self.ide.find_thread(checkout, branch, ctx.task.id)
        if found is not None:
            return self._adopt_session_thread(ctx, found, branch)
        spec = ThreadSpec(
            title=session_title(ctx.task.id, ctx.stage.name, ctx.task.title),
            worktree_base=ctx.task.branch,
            branch=branch,
            task_id=ctx.task.id,
            agent=agent,
        )
        try:
            started = self.ide.start_thread(checkout, ctx.message, spec)
        except ThreadBranchTaken as taken:
            return self._adopt_session_thread(ctx, taken.thread_id, branch)
        extra = self._log_extra(ctx, started.thread_id, started.run_id)
        logger.info("session thread started", extra={**extra, "branch": branch})
        run = ctx.run.model_copy(update={"agent_run_id": started.run_id})
        return self._session_started(run, branch, self.ide.show(started.thread_id))

    def _adopt_session_thread(self, ctx: StageContext, thread_id: str, branch: str) -> Started:
        state = self.ide.show(thread_id)
        self._require_branch(ctx, state, branch)
        extra = self._log_extra(ctx, thread_id, state.latest_run_id)
        logger.info("session thread adopted", extra={**extra, "branch": branch})
        run = ctx.run.model_copy(update={"agent_run_id": state.latest_run_id})
        return self._session_started(run, branch, state)

    def _session_started(self, run: RunLease, branch: str, state: ThreadState) -> Started:
        session = RunSession(thread_id=state.thread_id, branch=branch, worktree=state.worktree_path)
        run = run.model_copy(update={"heartbeat_at": state.last_activity, "session": session})
        return Started(run, RunFacts())

    def poll(self, ctx: StageContext) -> PollResult:
        if runs_in_session(ctx.stage):
            return self._poll_session(ctx)
        thread_id = ctx.task.thread_id
        if thread_id is None:
            return Running(ctx.run, RunFacts())
        return self._poll_thread(ctx, thread_id)

    def _poll_session(self, ctx: StageContext) -> PollResult:
        session = ctx.run.session
        if session is None:
            logger.warning(ERROR_SESSION_MISSING, extra=self._log_extra(ctx, None, None))
            return RunError(ERROR_SESSION_MISSING)
        result = self._poll_thread(ctx, session.thread_id)
        match result:
            case Running(run=run, facts=facts):
                return Running(self._with_worktree(run, session, facts.worktree), RunFacts())
            case Finished(report=report, facts=facts):
                self._release_session(ctx, session, facts.worktree or session.worktree)
                return Finished(report, RunFacts())
            case RunError():
                self._release_session(ctx, session, session.worktree)
                return result

    def _with_worktree(self, run: RunLease, session: RunSession, worktree: Path | None) -> RunLease:
        if worktree is None or worktree == session.worktree:
            return run
        return run.model_copy(update={"session": session.model_copy(update={"worktree": worktree})})

    def _release_session(
        self, ctx: StageContext, session: RunSession, worktree: Path | None
    ) -> None:
        extra = {
            **self._log_extra(ctx, session.thread_id, None),
            "branch": session.branch,
            "path": str(worktree),
        }
        checkout = ctx.config.target.checkout
        if checkout is None or worktree is None:
            logger.warning("session worktree left behind", extra=extra)
            return
        try:
            checked_session_branch(ctx.task, ctx.run.run_dir, session.branch)
            self.source_control.clean_up(checkout, worktree, session.branch)
        except SourceControlError as error:
            logger.warning("session worktree left behind", extra={**extra, "reason": str(error)})
            return
        logger.info("session worktree removed", extra=extra)

    def _poll_thread(self, ctx: StageContext, thread_id: str) -> PollResult:
        try:
            state = self.ide.show(thread_id)
        except ThreadNotFound:
            logger.warning(ERROR_THREAD_GONE, extra=self._log_extra(ctx, thread_id, None))
            return RunError(ERROR_THREAD_GONE)
        facts = thread_facts(state)
        run = adopt_latest_run(ctx.run, state, log_context_of(ctx))
        running = Running(run.model_copy(update={"heartbeat_at": state.last_activity}), facts)
        if run.agent_run_id is None:
            return running
        report = read_report(ctx.run_dir, ctx.stage)
        if report is not None and report.outcome is not Outcome.QUESTIONS and is_settled(state):
            return Finished(report, facts)
        match turn_state(state, run.agent_run_id):
            case TurnState.NOT_STARTED | TurnState.BUSY:
                return running
            case TurnState.FAILED:
                logger.warning(
                    ERROR_RUN_FAILED, extra=self._log_extra(ctx, thread_id, run.agent_run_id)
                )
                return RunError(ERROR_RUN_FAILED)
            case TurnState.WAITING:
                return Finished(question_report(report, state), facts)
            case TurnState.FINISHED:
                return self._settle_idle_turn(ctx, thread_id, running, facts, report)

    def _settle_idle_turn(
        self,
        ctx: StageContext,
        thread_id: str,
        running: Running,
        facts: RunFacts,
        report: StageReport | None,
    ) -> PollResult:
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
            extra={
                "task_id": ctx.task.id,
                "stage": ctx.stage.name,
                "attempt": ctx.task.attempt,
                "run_id": ctx.run.id,
            },
        )
        if runs_in_session(ctx.stage) and ctx.run.session is not None:
            self._release_session(ctx, ctx.run.session, ctx.run.session.worktree)

    def workdir(self, ctx: StageContext) -> Path | None:
        if runs_in_session(ctx.stage):
            return ctx.run.session.worktree if ctx.run.session else None
        return ctx.task.worktree
