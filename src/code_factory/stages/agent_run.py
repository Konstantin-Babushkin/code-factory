import logging

from code_factory.models import RunFacts, RunLease, ThreadState
from code_factory.ports import AgentIDE

logger = logging.getLogger(__name__)


def read_baseline(ide: AgentIDE, thread_id: str | None) -> str | None:
    if thread_id is None:
        return None
    return ide.show(thread_id).latest_run_id


def send_turn(ide: AgentIDE, thread_id: str, run: RunLease, message: str) -> RunLease:
    if run.agent_run_id is not None:
        return run
    if run.sent_at is None:
        latest = ide.show(thread_id).latest_run_id
        if latest is not None and latest != run.baseline_run_id:
            logger.info(
                "run adopted",
                extra={"run_id": run.id, "thread_id": thread_id, "agent_run_id": latest},
            )
            return run.model_copy(update={"agent_run_id": latest})
    receipt = ide.send(thread_id, message)
    logger.info(
        "turn sent",
        extra={"run_id": run.id, "thread_id": thread_id, "agent_run_id": receipt.run_id},
    )
    return run.model_copy(update={"agent_run_id": receipt.run_id})


def thread_facts(state: ThreadState) -> RunFacts:
    return RunFacts(branch=state.branch, worktree=state.worktree_path)
