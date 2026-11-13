import logging
from collections.abc import Sequence
from pathlib import Path

from code_factory.models import Clean, Conflict, Outcome, RunFacts, RunLease
from code_factory.ports import AgentIDE, SourceControl, ThreadNotFound
from code_factory.reports import RebaseResult
from code_factory.stages.agent_run import (
    ERROR_RUN_FAILED,
    ERROR_THREAD_GONE,
    TurnState,
    log_context_of,
    read_baseline,
    send_turn,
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
from code_factory.stages.worktree import commit_leftovers_safely

logger = logging.getLogger(__name__)

ERROR_REBASE_GONE = "rebase no longer in progress"
ERROR_BASE_UNKNOWN = "rebased base sha unknown"


def conflict_message(base_ref: str, files: Sequence[str]) -> str:
    listed = "\n".join(f"- {name}" for name in files)
    return (
        f"Rebasing this task branch onto {base_ref} stopped on conflicts in:\n{listed}\n\n"
        "Resolve the conflict markers in those files and run `git add` on each of them. "
        "Do not commit, and do not continue or abort the rebase: the runner continues it "
        "when your turn ends. There is nothing to report."
    )


def unresolved_questions(base_ref: str, files: Sequence[str], rounds: int) -> str:
    listed = "\n".join(f"- {name}" for name in files)
    return (
        f"The rebase onto {base_ref} still conflicts after {rounds} attempts and was aborted. "
        f"The task branch is unchanged. Conflicted files:\n{listed}"
    )


class RebaseExecutor:
    def __init__(self, ide: AgentIDE, source_control: SourceControl) -> None:
        self.ide = ide
        self.source_control = source_control

    def prepare(self, ctx: StageContext) -> RunIntent:
        self._targets(ctx)
        return RunIntent(baseline_run_id=read_baseline(self.ide, ctx.task.thread_id))

    def start(self, ctx: StageContext) -> Started:
        worktree, thread_id = self._targets(ctx)
        commit_leftovers_safely(self.source_control, worktree)
        base_sha = self.source_control.fetch_base(worktree, ctx.task.base_ref)
        outcome = self.source_control.rebase(worktree, base_sha)
        facts = RunFacts(base_sha=base_sha)
        match outcome:
            case Clean():
                logger.info("rebase clean", extra=_log_extra(ctx, thread_id, 0))
                return Started(ctx.run, facts)
            case Conflict(files=files):
                logger.info("rebase conflict sent", extra=_log_extra(ctx, thread_id, len(files)))
                message = conflict_message(ctx.task.base_ref, files)
                run = send_turn(self.ide, thread_id, ctx.run, message, log_context_of(ctx))
                return Started(run.model_copy(update={"heartbeat_at": ctx.now}), facts)

    def poll(self, ctx: StageContext) -> PollResult:
        base_sha = ctx.task.base_sha
        if base_sha is None:
            logger.warning(ERROR_BASE_UNKNOWN, extra=_log_extra(ctx, ctx.task.thread_id, 0))
            return RunError(ERROR_BASE_UNKNOWN)
        facts = RunFacts(base_sha=base_sha)
        if ctx.run.agent_run_id is None:
            return Finished(RebaseResult(outcome=Outcome.OK, base_sha=base_sha), facts)
        worktree, thread_id = ctx.task.worktree, ctx.task.thread_id
        if worktree is None or thread_id is None:
            return RunError(ERROR_THREAD_GONE)
        try:
            state = self.ide.show(thread_id)
        except ThreadNotFound:
            logger.warning(ERROR_THREAD_GONE, extra=_log_extra(ctx, thread_id, 0))
            return RunError(ERROR_THREAD_GONE)
        match turn_state(state, ctx.run.agent_run_id):
            case TurnState.NOT_STARTED | TurnState.BUSY:
                run = ctx.run.model_copy(update={"heartbeat_at": state.last_activity})
                return Running(run, facts)
            case TurnState.FAILED:
                logger.warning(ERROR_RUN_FAILED, extra=_log_extra(ctx, thread_id, 0))
                return RunError(ERROR_RUN_FAILED)
            case TurnState.FINISHED | TurnState.WAITING:
                return self._settle_turn(ctx, worktree, thread_id, base_sha)

    def cancel(self, ctx: StageContext) -> None:
        logger.warning("rebase turn cannot be interrupted", extra=_log_extra(ctx, None, 0))

    def workdir(self, ctx: StageContext) -> Path | None:
        return ctx.task.worktree

    def _targets(self, ctx: StageContext) -> tuple[Path, str]:
        worktree, thread_id = ctx.task.worktree, ctx.task.thread_id
        if worktree is None:
            raise StageSetupError(ctx.stage.name, "no worktree yet")
        if thread_id is None:
            raise StageSetupError(ctx.stage.name, "no task thread yet")
        return worktree, thread_id

    def _settle_turn(
        self, ctx: StageContext, worktree: Path, thread_id: str, base_sha: str
    ) -> PollResult:
        if not self.source_control.rebase_in_progress(worktree):
            logger.warning(ERROR_REBASE_GONE, extra=_log_extra(ctx, thread_id, 0))
            return RunError(ERROR_REBASE_GONE)
        facts = RunFacts(base_sha=base_sha)
        match self.source_control.continue_rebase(worktree):
            case Clean():
                logger.info("rebase continued", extra=_log_extra(ctx, thread_id, 0))
                return Finished(RebaseResult(outcome=Outcome.OK, base_sha=base_sha), facts)
            case Conflict(files=files):
                return self._retry_or_abort(ctx, worktree, thread_id, base_sha, files)

    def _retry_or_abort(
        self, ctx: StageContext, worktree: Path, thread_id: str, base_sha: str, files: Sequence[str]
    ) -> PollResult:
        facts = RunFacts(base_sha=base_sha)
        rounds = ctx.run.rounds + 1
        if rounds >= ctx.config.max_attempts_per_stage:
            self.source_control.abort_rebase(worktree)
            logger.warning("rebase aborted", extra=_log_extra(ctx, thread_id, len(files)))
            report = RebaseResult(
                outcome=Outcome.NEEDS_HUMAN,
                base_sha=base_sha,
                conflicted_files=list(files),
                questions=unresolved_questions(ctx.task.base_ref, files, rounds),
            )
            return Finished(report, facts)
        receipt = self.ide.send(thread_id, conflict_message(ctx.task.base_ref, files))
        logger.info("rebase conflict sent", extra=_log_extra(ctx, thread_id, len(files)))
        run: RunLease = ctx.run.model_copy(
            update={"agent_run_id": receipt.run_id, "rounds": rounds, "heartbeat_at": ctx.now}
        )
        return Running(run, facts)


def _log_extra(ctx: StageContext, thread_id: str | None, count: int) -> dict[str, str | int | None]:
    return {
        "task_id": ctx.task.id,
        "stage": ctx.stage.name,
        "attempt": ctx.task.attempt,
        "run_id": ctx.run.id,
        "thread_id": thread_id,
        "count": count,
    }
