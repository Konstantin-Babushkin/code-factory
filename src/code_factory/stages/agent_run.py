import logging
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from code_factory.models import Outcome, RunFacts, RunLease, StageSpec, ThreadState, ThreadStatus
from code_factory.ports import AgentIDE
from code_factory.reports import REPORT_FILE, StageReport, report_command, report_model_for
from code_factory.stages.registry import StageContext

logger = logging.getLogger(__name__)

ERROR_RUN_FAILED = "agent run failed"
ERROR_THREAD_GONE = "thread not found"
ERROR_SESSION_MISSING = "run session missing"
ERROR_NO_REPORT_AFTER_NUDGE = "no report after nudge"
NUDGE_TEXT = (
    "Your last turn ended without a report. "
    "Report your artifact, or explain in this thread why you cannot."
)
WAITING_TEXT = "The agent is waiting for an answer in its thread."


class TurnState(StrEnum):
    NOT_STARTED = "not_started"
    BUSY = "busy"
    FINISHED = "finished"
    WAITING = "waiting_for_answer"
    FAILED = "run_failed"


@dataclass(frozen=True)
class RunLogContext:
    task_id: str
    stage: str
    attempt: int


def log_context_of(ctx: StageContext) -> RunLogContext:
    return RunLogContext(task_id=ctx.task.id, stage=ctx.stage.name, attempt=ctx.task.attempt)


def read_baseline(ide: AgentIDE, thread_id: str | None) -> str | None:
    if thread_id is None:
        return None
    return ide.show(thread_id).latest_run_id


def send_turn(
    ide: AgentIDE, thread_id: str, run: RunLease, message: str, log: RunLogContext
) -> RunLease:
    if run.agent_run_id is not None:
        return run
    if run.sent_at is None:
        latest = ide.show(thread_id).latest_run_id
        if latest is not None and latest != run.baseline_run_id:
            logger.info(
                "run adopted",
                extra={
                    "task_id": log.task_id,
                    "stage": log.stage,
                    "attempt": log.attempt,
                    "run_id": run.id,
                    "thread_id": thread_id,
                    "agent_run_id": latest,
                },
            )
            return run.model_copy(update={"agent_run_id": latest})
    receipt = ide.send(thread_id, message)
    logger.info(
        "turn sent",
        extra={
            "task_id": log.task_id,
            "stage": log.stage,
            "attempt": log.attempt,
            "run_id": run.id,
            "thread_id": thread_id,
            "agent_run_id": receipt.run_id,
        },
    )
    return run.model_copy(update={"agent_run_id": receipt.run_id})


def adopt_latest_run(run: RunLease, state: ThreadState, log: RunLogContext) -> RunLease:
    latest = state.latest_run_id
    if run.agent_run_id is not None or latest is None or latest == run.baseline_run_id:
        return run
    logger.info(
        "run adopted",
        extra={
            "task_id": log.task_id,
            "stage": log.stage,
            "attempt": log.attempt,
            "run_id": run.id,
            "thread_id": state.thread_id,
            "agent_run_id": latest,
        },
    )
    return run.model_copy(update={"agent_run_id": latest})


def thread_facts(state: ThreadState) -> RunFacts:
    return RunFacts(branch=state.branch, worktree=state.worktree_path)


def turn_state(state: ThreadState, agent_run_id: str) -> TurnState:
    if state.latest_run_id != agent_run_id:
        return TurnState.NOT_STARTED
    match state.status:
        case ThreadStatus.IDLE:
            return TurnState.FINISHED
        case ThreadStatus.BUSY:
            return TurnState.BUSY
        case ThreadStatus.WAITING_FOR_ANSWER:
            return TurnState.WAITING
        case ThreadStatus.FAILED:
            return TurnState.FAILED


def is_settled(state: ThreadState) -> bool:
    return state.status in (ThreadStatus.IDLE, ThreadStatus.WAITING_FOR_ANSWER)


def has_open_request(state: ThreadState) -> bool:
    return state.status is ThreadStatus.WAITING_FOR_ANSWER


def read_report(run_dir: Path, stage: StageSpec) -> StageReport | None:
    path = run_dir / REPORT_FILE
    if not path.is_file():
        return None
    try:
        return report_model_for(stage).model_validate_json(path.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, ValidationError:
        logger.warning("report invalid", extra={"stage": stage.name, "run_dir": str(run_dir)})
        return None


def nudge_message(task_id: str, stage: str) -> str:
    return f"{NUDGE_TEXT}\n\n{report_command(task_id, stage)}"


def question_report(report: StageReport | None, state: ThreadState) -> StageReport:
    base = report if report is not None and report.outcome is Outcome.QUESTIONS else None
    base = base or StageReport(outcome=Outcome.QUESTIONS)
    if base.questions:
        return base
    parts = [state.last_message or WAITING_TEXT]
    if state.link:
        parts.append(f"Thread: {state.link}")
    return base.model_copy(update={"questions": "\n\n".join(parts)})
